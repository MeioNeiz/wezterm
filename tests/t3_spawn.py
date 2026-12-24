"""cc-spawn --t3 on an isolated T3 with a fake claude and a fake mux.
python3 -B tests/t3_spawn.py [Start|Native|Choice|Faults|Kills|Notice]"""
import json
import os
import shutil
import signal
import subprocess
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from t3_server import REPO, Case, enter, wait_until

import t3_link  # noqa: E402
import t3_spawn
from t3_client import Client, T3Error, Uncertain, Unsent, new_id

PARENT = '22222222-2222-4222-8222-222222222222'
# Records each pane's command, and does what $HOME/mux.<verb> says first
WZCLI = r'''#!/bin/bash
verb=$1
[[ -f $HOME/mux.$verb ]] && . "$HOME/mux.$verb"
case $verb in
list) echo '[{"window_id":1,"tab_id":1,"pane_id":5,"workspace":"w","size":{"cols":400},
	"left_col":0,"top_row":0,"is_zoomed":false,"title":"x","tab_title":"","tty_name":"/dev/pts/x"}]' ;;
spawn | split-pane)
	while [[ $1 != -- ]]; do shift; done
	shift
	printf '%s\0' "$@" >"$HOME/panes/$$"
	echo 77 ;;
*) echo "$*" >>"$HOME/mux.log" ;;
esac
'''


class Spawn(Case):
    def setUp(self):
        self.home, self.repo = self.server.home, self.server.repo
        self.panes = self.home/'panes'
        shutil.rmtree(self.panes, ignore_errors=True)
        self.panes.mkdir()
        self.bin = self.home/'.claude/bin'
        self.bin.mkdir(exist_ok=True)
        for old in [*self.home.glob('mux.*'), *self.home.glob('wz.*')]:
            old.unlink()
        for name in ('cc-spawn', 'cc-account', 'cc-t3-ui'):
            if not (self.bin/name).is_symlink():
                (self.bin/name).symlink_to(REPO/'bin'/name)
        self.script('wzcli', WZCLI)
        self.script('cc-roster', '#!/bin/sh\n')
        self.script('cc-codex', '#!/bin/sh\n')
        self.script('wz', '#!/bin/bash\n[[ -f $HOME/wz.no ]] && echo x >>"$HOME/wz.no" && exit 1\n'
                    'printf "%s\\n" "$*" >>"$HOME/wz.log"\n')
        self.switch(None)
        self.n = f'a-{new_id()[:6]}'

    def script(self, name, text):
        (self.bin/name).unlink(missing_ok=True)
        (self.bin/name).write_text(text)
        (self.bin/name).chmod(0o755)

    def switch(self, words):
        path = self.home/'.config/wezterm/t3-default'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        if words:
            path.write_text(words + '\n')

    def start(self, *args, prompt=None, **env):
        cmd = ['bash', str(self.bin/'cc-spawn'), '--cwd', str(env.pop('cwd', self.repo)),
               *map(str, args)]
        return subprocess.Popen(cmd + (['--', prompt] if prompt else []), text=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True,
                                env={**self.server.env, 'WEZTERM_PANE': '5', 'SHELL': '/bin/bash',
                                     **env})

    def spawn(self, *args, prompt='hello', rc=0, **env):
        p = self.start('--name', self.n, *args, prompt=prompt, **env)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, rc, out + err)
        return out.strip(), err

    def commands(self):
        return [p.read_bytes().decode().split('\0')[:-1] for p in self.panes.iterdir()]

    def native(self):
        return [c for c in self.commands() if 'claude' in c or 'run' in c]

    def threads(self, name=None):
        with t3_spawn.T3() as t3:
            return [t for t in t3.shell.rows() if t['title'] == (name or self.n)]

    def told(self, text):
        """How often an agent in T3 was given it"""
        time.sleep(0.5)
        return sum(p == text for p in self.server.prompts())


class Start(Spawn):
    def test_one_thread_as_asked_and_its_pane(self):
        out, err = self.spawn('--t3', '--model', 'sonnet', '--effort', 'low', prompt='-x  "y"\nz')
        self.assertEqual(out, '77')
        self.assertIn(f'started {self.n}', err)
        thread, = self.threads()
        self.assertEqual(thread['modelSelection']['model'], 'claude-sonnet-5-6')
        self.assertIn({'id': 'effort', 'value': 'low'}, thread['modelSelection']['options'])
        self.assertEqual(thread['runtimeMode'], 'full-access')
        cmd, = self.commands()
        self.assertEqual(cmd[-3:], [str(self.bin/'cc-t3-ui'), '--pick', thread['id']])
        self.assertTrue(wait_until(lambda: self.told('-x  "y"\nz') == 1))
        shown = self.ui(command=cmd)
        shown.until('Echo: -x')
        self.assertIn(self.n, shown.screen.text())

    def test_settings_choose_what_is_not_given(self):
        (self.home/'.claude/settings.json').write_text(
            '{"model": "opus[1m]", "effortLevel": "xhigh"}')
        self.addCleanup((self.home/'.claude/settings.json').unlink)
        self.spawn('--t3')
        chosen = self.threads()[0]['modelSelection']
        self.assertEqual((chosen['model'], chosen['options']),
                         ('claude-opus-5-6', [{'id': 'effort', 'value': 'xhigh'}]))

    def test_folder_below_the_project(self):
        sub = self.repo/'sub'
        sub.mkdir(exist_ok=True)
        self.spawn('--t3', cwd=sub, prompt=f'run pwd > {self.home}/where')
        self.assertTrue(wait_until((self.home/'where').exists))
        time.sleep(0.2)
        self.assertEqual((self.home/'where').read_text().strip(), str(sub.resolve()))

    def test_worktree(self):
        self.spawn('--t3', '--worktree=guard', prompt=f'run pwd > {self.home}/tree')
        path = self.repo/'.claude/worktrees/guard'
        self.assertTrue(wait_until((self.home/'tree').exists))
        time.sleep(0.2)
        self.assertEqual((self.home/'tree').read_text().strip(), str(path.resolve()))
        self.assertEqual(t3_spawn.git(path, 'branch', '--show-current'), 'worktree-guard')

    def test_without_a_prompt(self):
        self.spawn('--t3', '--interactive', prompt=None)
        thread, = self.threads()
        with t3_spawn.T3() as t3:
            self.assertFalse(t3.thread(thread['id']).messages)

    def test_the_gate_on_wsl(self):
        self.script('wezterm', '#!/bin/sh\n')
        self.addCleanup((self.bin/'wezterm').unlink)
        # The pane's sh has to run for the gate to be opened
        self.script('wzcli', WZCLI.replace("\techo 77 ;;", '\tcd /; UI=1 "$@" </dev/null '
                                           '>/dev/null 2>&1 &\n\techo 77 ;;'))
        self.spawn('--t3', '--right', '--squeeze', prompt='gated')
        self.assertTrue(wait_until(lambda: self.told('gated')))
        self.assertEqual((self.told('gated'), len(self.threads())), (1, 1))

    def test_dry_run_makes_nothing(self):
        out, _ = self.spawn('--t3', '--dry-run', '--worktree')
        self.assertIn('T3 thread, claude-', out)
        self.assertEqual((self.threads(), self.commands()), ([], []))
        self.assertFalse((self.repo/'.claude/worktrees'/self.n).exists())


class Native(Spawn):
    def went_native(self, why, *args, **kw):
        _, err = self.spawn(*args, **kw)
        self.assertIn('native, not T3: ', err)
        self.assertIn(why, err)
        self.assertEqual((len(self.native()), len(self.commands())), (1, 1))
        self.assertEqual(self.threads(), [])

    def test_off_unless_switched_on_per_provider(self):
        for words, args, t3 in ((None, (), 0), ('codex', (), 0), ('claude', ('--native',), 0),
                                ('codex claude', (), 1)):
            with self.subTest(words=words, args=args):
                self.setUp()
                self.switch(words)
                _, err = self.spawn(*args)
                self.assertEqual((len(self.threads()), len(self.native())), (t3, 1 - t3))
                self.assertNotIn('not T3', err)

    def test_what_t3_cannot_do(self):
        self.went_native('--ask cannot', '--t3', '--ask')
        self.setUp()
        self.went_native('--ask cannot', '--t3', '--ask', '--codex', '--print-sid')
        self.setUp()
        self.setUp()
        _, err = self.spawn('--t3', '--resume', PARENT, prompt=None)
        self.assertIn('--resume cannot', err)
        self.assertEqual(len(self.native()), 1)

    def test_no_model_effort_or_provider(self):
        self.went_native('does not offer the model', '--t3', '--model', 'claude-none-9')
        self.setUp()
        self.went_native('does not offer effort', '--t3', '--model', 'haiku-4-5'
                         .replace('haiku', 'claude-haiku'), '--effort', 'low')
        self.setUp()
        self.went_native("T3's Codex provider", '--t3', '--codex')
        self.setUp()
        (self.home/'.claude/accounts').write_text(
            'personal ~/.claude a@example.invalid *\nwork ~/.claude-work b@example.invalid\n')
        self.addCleanup((self.home/'.claude/accounts').unlink)
        self.went_native('no T3 Claude provider logs in from', '--t3', '--account', 'work')

    def test_a_fallback_from_the_default_is_a_toast(self):
        self.switch('claude')
        self.went_native('does not offer the model', '--model', 'claude-none-9')
        self.assertIn(f'{self.n} is native', (self.home/'wz.log').read_text())

    def test_t3_down(self):
        _, err = self.spawn('--t3', T3CODE_HOME=str(self.home/'none'))
        self.assertIn('T3 Code is not running', err)
        self.assertEqual(len(self.native()), 1)

    def test_one_name_asked_for_three_times_at_once(self):
        ps = [self.start('--name', self.n, '--t3', prompt=f'twin {i}') for i in range(3)]
        for p in ps:
            p.communicate(timeout=60)
        self.assertEqual(sorted(p.returncode for p in ps), [0, 1, 1])
        self.assertEqual((len(self.threads()), len(self.native())), (1, 0))

    def test_ways_to_write_the_switch(self):
        for words in ('Claude', 'claude,codex', 'codex\nclaude', 'claude\r'):
            with self.subTest(words):
                self.switch(words)
                self.assertIn('T3 thread', self.spawn('--dry-run')[0])
        self.switch('claud')
        out, err = self.spawn('--dry-run')
        self.assertNotIn('T3 thread', out)
        self.assertIn('only claude, codex and handover are known', err)

    def test_a_held_name(self):
        self.spawn('--t3')
        _, err = self.spawn('--t3', rc=1)
        self.assertIn('held by a T3 thread', err)
        self.assertEqual((len(self.threads()), self.native()), (1, []))


class CcT3(Spawn):
    """The same launch without a pane: cc-t3 start"""

    def cc_t3(self, *args, rc=0, stdin='', cwd=None):
        if not (self.bin/'cc-t3').is_symlink():
            (self.bin/'cc-t3').symlink_to(REPO/'bin/cc-t3')
        r = subprocess.run(['bash', self.bin/'cc-t3', 'start', *map(str, args)], text=True,
                           capture_output=True, input=stdin, timeout=60, cwd=cwd or self.repo,
                           env={**self.server.env, 'SHELL': '/bin/bash'})
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stderr if rc else r.stdout

    def test_prints_the_thread_and_its_session(self):
        words = '-x  "y"\nz '
        out = self.cc_t3('--name', self.n, '--model', 'claude-opus-4-6[1m]', '-', stdin=words)
        thread, = self.threads()
        with t3_spawn.T3() as t3:
            self.assertEqual(out, f"{thread['id']}\t{t3.thread(thread['id']).sid()}\n")
            said = [m['text'] for m in t3.thread(thread['id']).messages.values()
                    if m['role'] == 'user']
        self.assertEqual(said, [words])
        chosen = thread['modelSelection']
        self.assertEqual(chosen['model'], 'claude-opus-4-6')
        self.assertIn({'id': 'contextWindow', 'value': '1m'}, chosen['options'])
        self.assertEqual(self.commands(), [])
        self.assertIn('is held by a T3 thread', self.cc_t3('--name', self.n, 'x', rc=1))

    def test_a_worktree_from_a_branch(self):
        def git(*args):
            return subprocess.run(['git', '-C', self.repo, *args], check=True, text=True,
                                  capture_output=True).stdout.strip()
        first = git('rev-parse', 'HEAD')
        git('branch', 'older-' + self.n)
        git('-c', 'user.name=x', '-c', 'user.email=x@example.invalid', 'commit', '-q',
            '--allow-empty', '-m', 'newer')
        self.cc_t3('--name', self.n, '--worktree', 'older-' + self.n, 'x')
        path = self.repo/'.claude/worktrees'/self.n
        self.assertEqual(t3_spawn.git(path, 'rev-parse', 'HEAD'), first)
        with t3_spawn.T3() as t3:
            self.assertEqual(t3.thread(self.threads()[0]['id']).thread['worktreePath'], str(path))
        self.assertIn('no worktree: ', self.cc_t3('--name', self.n + 'b', '--worktree', 'none', 'x',
                                                  rc=1))
        self.assertEqual(self.threads(self.n + 'b'), [])

    def test_no_provider(self):
        (self.home/'.claude/accounts').write_text(
            'personal ~/.claude a@example.invalid *\nwork ~/.claude-work b@example.invalid\n')
        self.addCleanup((self.home/'.claude/accounts').unlink)
        self.assertIn('no T3 Claude provider logs in from',
                      self.cc_t3('--account', 'work', '--name', self.n, 'x', rc=1))
        self.assertEqual(self.threads(), [])


class Folders(Spawn):
    """All run in T3, in a project that is made when there is none"""

    def where(self, name=None):
        with t3_spawn.T3() as t3:
            t, = [t for t in t3.shell.rows() if t['title'] == (name or self.n)]
            return t3.shell.projects[t['projectId']]['workspaceRoot'], t.get('worktreePath')

    def test_a_folder_at_home(self):
        notes = self.home/'notes'
        notes.mkdir()
        self.spawn('--t3', cwd=notes, prompt='in the notes')
        self.assertEqual(self.where(), (str(self.home), str(notes)))
        self.assertTrue(wait_until(lambda: self.told('in the notes') == 1))
        self.assertEqual(self.native(), [])

    def test_a_folder_outside_home(self):
        other = self.server.root/'drive/games'
        other.mkdir(parents=True)
        self.spawn('--t3', cwd=other, prompt='from out there')
        self.assertEqual(self.where(), (str(self.home), str(other)))
        self.assertTrue(wait_until(lambda: self.told('from out there') == 1))
        self.assertEqual(self.native(), [])

    def test_a_new_repository_and_two_at_once(self):
        repo = self.home/'code/api'
        repo.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', repo], check=True)
        both = [self.start('--name', self.n + x, '--t3', prompt='to ' + self.n + x, cwd=repo)
                for x in 'ab']
        for p in both:
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, out + err)
        for x in 'ab':
            self.assertEqual(self.where(self.n + x)[0], str(repo))
            self.assertTrue(wait_until(lambda: self.told('to ' + self.n + x) == 1))
        with t3_spawn.T3() as t3:
            self.assertEqual(1, [p['workspaceRoot'] for p in t3.shell.projects.values()]
                             .count(str(repo)))


class Choice(unittest.TestCase):
    """What a machine with both providers offers, planted: this T3 has no Codex"""

    def test_the_provider_of_an_account(self):
        home = str(t3_spawn.Path.home())
        ready = {'enabled': True, 'installed': True, 'status': 'ready'}
        config = {'settings': {'providerInstances': {
            'claudeAgent': {'driver': 'claudeAgent'},
            'odd': {'driver': 'claudeAgent', 'config': {'homePath': home + '/.claude'}},
            'work': {'driver': 'claudeAgent', 'config': {'homePath': '~/.claude-work/'}}}},
            'providers': [{'instanceId': n, **ready} for n in ('claudeAgent', 'odd', 'codex')] +
                         [{'instanceId': 'work', **ready, 'enabled': False}]}
        for driver, folder, want in (('claudeAgent', '', 'claudeAgent'), ('codex', '', 'codex'),
                                     ('claudeAgent', home + '/.claude', 'claudeAgent')):
            self.assertEqual(t3_spawn.instance(config, driver, folder), want)
        with self.assertRaisesRegex(t3_spawn.No, 'is off'):
            t3_spawn.instance(config, 'claudeAgent', home + '/.claude-work')
        config['providers'][-1]['enabled'] = True
        self.assertEqual(t3_spawn.instance(config, 'claudeAgent', home + '/.claude-work'), 'work')

    def test_codex_model_and_effort(self):
        levels = {'id': 'reasoningEffort', 'values': ['low', 'medium', 'high']}
        offers = [{'instance': 'codex', 'model': m, 'name': m, 'options': [levels]}
                  for m in ('gpt-b', 'gpt-a')]
        got = t3_spawn.selection(offers, 'codex', '', '', (None, 'medium'))
        self.assertEqual((got['model'], got['options']),
                         ('gpt-b', [{'id': 'reasoningEffort', 'value': 'medium'}]))
        got = t3_spawn.selection(offers, 'codex', 'gpt-a', 'high', (None, 'medium'))
        self.assertEqual((got['model'], got['options'][0]['value']), ('gpt-a', 'high'))
        with self.assertRaises(t3_spawn.No):
            t3_spawn.selection(offers, 'codex', '', 'max', (None, None))


class Faults(Spawn):
    """In process: the reply is lost at the client, whatever T3 did with the command"""

    def lose(self, tag, times, before=False, error=Uncertain):
        real, left = Client.call, [times]

        def call(client, name, payload, *a, **kw):
            kind = payload.get('type') or name
            if kind == tag and left[0]:
                left[0] -= 1
                if not before:
                    real(client, name, payload, *a, **kw)
                raise error('lost')
            return real(client, name, payload, *a, **kw)
        return mock.patch.object(Client, 'call', call)

    def make(self):
        return t3_spawn.make(self.t3, types.SimpleNamespace(
            provider='claude', cwd=self.repo, home='', name=self.n, model='', effort='',
            worktree=None, access=t3_spawn.ACCESS, sid=False))

    def setUp(self):
        super().setUp()
        self.t3 = self.enterContext(t3_spawn.T3())

    def give(self, made, text):
        with mock.patch.object(t3_spawn, 'parent', lambda: None):
            t3_spawn.send(self.t3, made, text)

    def test_the_thread_asked_for_again(self):
        with self.lose('orchestration.launchThread', 2):
            self.make()
        self.assertEqual(len(self.threads()), 1)

    def test_the_thread_never_confirmed_leaves_none(self):
        with self.lose('orchestration.launchThread', 99), \
                mock.patch.object(t3_spawn.settle, '__defaults__', (1,)), \
                self.assertRaises(t3_spawn.No) as no:
            self.make()
        self.assertEqual((no.exception.code, self.threads()), (t3_spawn.NO, []))

    def test_the_prompt_asked_for_again(self):
        for before in (False, True):
            tid = self.make()
            with self.lose('message.dispatch', 2, before):
                self.give(tid, f'again {before}')
            self.assertTrue(wait_until(lambda: self.told(f'again {before}')))
            self.assertEqual(self.told(f'again {before}'), 1)
            self.setUp()

    def test_the_prompt_never_confirmed_is_not_a_no(self):
        tid = self.make()
        with self.lose('message.dispatch', 99), \
                mock.patch.object(t3_spawn.settle, '__defaults__', (1,)), \
                self.assertRaises(t3_spawn.No) as no:
            self.give(tid, 'maybe')
        self.assertEqual(no.exception.code, t3_spawn.MAYBE)
        self.assertFalse(t3_spawn.drop(self.t3, tid))
        self.assertTrue(wait_until(lambda: self.told('maybe')))
        self.assertEqual(self.told('maybe'), 1)

    def test_a_refusal_after_a_lost_reply_is_a_maybe(self):
        answers = [Uncertain('lost'), T3Error('no')]
        with self.assertRaises(Uncertain):
            t3_spawn.settle(mock.Mock(side_effect=answers))
        for error in (T3Error, Unsent):
            with self.assertRaises(error) as got:
                t3_spawn.settle(mock.Mock(side_effect=error('no')), 0)
            self.assertNotIsInstance(got.exception, Uncertain)

    def test_a_thread_with_a_message_takes_no_prompt(self):
        tid = self.make()
        self.give(tid, 'first')
        with self.assertRaises(t3_spawn.No) as no:
            self.give(tid, 'second')
        self.assertEqual((no.exception.code, self.told('second')), (t3_spawn.MAYBE, 0))


class Kills(Spawn):
    def test_the_pane_does_not_open(self):
        (self.home/'mux.spawn').write_text('exit 1\n')
        _, err = self.spawn('--t3', '--window', '--workspace', 'new', '--worktree=gone', rc=1)
        self.assertIn('would not open a pane', err)
        self.assertTrue(wait_until(lambda: not self.threads()))
        self.assertEqual(self.commands(), [])
        self.assertFalse((self.repo/'.claude/worktrees/gone').exists())
        self.assertEqual(t3_spawn.git(self.repo, 'branch', '--list', 'worktree-gone'), '')

    def test_a_refused_prompt_never_asks_t3_again(self):
        """An explicit --t3 is still in the arguments cc-spawn starts itself with"""
        copy, asked = self.home/'copy', self.home/'asked'
        for folder in ('bin', 'fleet'):
            (copy/folder).mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO/'bin/cc-spawn', copy/'bin')
        asked.unlink(missing_ok=True)
        (copy/'fleet/t3_spawn.py').write_text(
            'import sys\n'
            f'open({str(asked)!r}, "a").write("x")\n'
            f'print("0", "thread:x", {str(self.repo)!r}, "n", "m", "", sep="\\x1f", flush=True)\n'
            'sys.stdin.readline()\nprint("3", "refused", sep="\\x1f", flush=True)\n')
        link = self.bin/'cc-spawn'
        link.unlink()
        link.symlink_to(copy/'bin/cc-spawn')
        try:
            p = self.start('--name', self.n, '--t3', prompt='refused')
            _, err = p.communicate(timeout=20)
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
            link.unlink()
            link.symlink_to(REPO/'bin/cc-spawn')
        self.assertEqual((p.returncode, asked.read_text()), (0, 'x'), err)
        self.assertEqual(len(self.native()), 1)

    def stopped_after_the_pane(self, *args):
        (self.home/'mux.split-pane').write_text(
            f'[[ " $* " == *cc-t3-ui* ]] && kill -9 {self.server.process.pid} && sleep 0.5\n')
        try:
            return self.spawn('--t3', '--right', '--squeeze', *args, prompt='lost server')[1]
        finally:
            (self.home/'mux.split-pane').unlink()
            self.server.down()
            self.server.up()

    def test_t3_stops_after_the_pane(self):
        """Never given to T3, so one native agent, and the pane on the thread is closed. The
        thread T3 brings back goes too, and its name is free at once"""
        err = self.stopped_after_the_pane('--worktree=lost')
        self.assertIn('native, not T3: it did not take the prompt', err)
        self.assertEqual(len(self.native()), 1)
        self.assertIn('kill-pane --pane-id 77', (self.home/'mux.log').read_text())
        old = [t['id'] for t in self.threads()]
        _, err = self.spawn('--t3', prompt='next one')
        self.assertNotIn('native', err)
        self.assertTrue(wait_until(lambda: not {t['id'] for t in self.threads()} & set(old), 25))
        self.assertTrue(wait_until(lambda: not list(
            (self.home/'.claude/fleet/t3-finish').glob('drop-*.json')), 25))
        self.assertEqual(len(self.threads()), 1)
        self.assertEqual((self.told('lost server'), self.told('next one')), (0, 1))

    def test_the_late_removal_leaves_what_is_used(self):
        """A thread written in is somebody's"""
        with t3_spawn.T3() as t3:
            thread = self.server.start('hello', self.n)
            self.assertTrue(wait_until(lambda: thread.runs and not thread.active()))
            for tid in (thread.id, 'thread:not-there'):
                path = t3_spawn.pending()/'drop-x.json'
                t3_spawn.write(path, {'drop': tid, 'at': time.time()})
                t3_spawn.step(t3, path, json.loads(path.read_text()), {}, {})
                self.assertFalse(path.exists())
                self.assertTrue(self.threads())

    def test_killed_at_any_moment(self):
        began = time.monotonic()
        self.spawn('--t3', prompt='timing')
        whole = time.monotonic() - began
        seen = set()
        for i in range(10):
            self.setUp()
            text = f'kill {i}'
            p = self.start('--t3', '--name', self.n, prompt=text)
            time.sleep(whole * (i + 0.5) / 9)
            try:
                os.killpg(p.pid, signal.SIGKILL if i % 2 else signal.SIGTERM)
            except ProcessLookupError:
                pass
            p.communicate(timeout=30)
            seen.add(self.settled(text))
        print(f'\nkilled over {whole:.1f}s, (threads, panes, prompts) after: {sorted(seen)}')

    def settled(self, text):
        """One agent with the prompt in a pane, or no agent and no thread"""
        self.assertTrue(wait_until(lambda: self.told(text) or not self.threads(), 10), text)
        told, rows = self.told(text), self.threads()
        self.assertEqual((self.native(), len(rows)), ([], told), text)
        self.assertLessEqual(told, len(self.commands()), text)
        return len(rows), len(self.commands()), told

    def killed_in(self, verb, hook, text, last=''):
        """cc-spawn and all it started, at a known point"""
        script = WZCLI.replace('\techo 77 ;;', f'\t{last}\n\techo 77 ;;')
        self.script('wzcli', script)
        (self.home/f'mux.{verb}').write_text(hook)
        p = self.start('--t3', '--name', self.n, '--right', '--squeeze', prompt=text)
        p.communicate(timeout=30)
        self.assertEqual(p.returncode, -signal.SIGKILL)
        return self.settled(text)

    def test_killed_between_thread_and_pane(self):
        die = f'touch {self.home}/mux.hit; kill -9 -- -$(ps -o pgid= -p $$ | tr -d " ")\n'
        self.assertEqual(self.killed_in('split-pane', die, 'no pane'), (0, 0, 0))
        self.assertTrue((self.home/'mux.hit').exists())

    def test_killed_between_pane_and_prompt(self):
        die = 'kill -9 -- -$(ps -o pgid= -p $$ | tr -d " ")'
        self.assertEqual(self.killed_in('none', '', 'no prompt', die), (0, 1, 0))

    def test_killed_while_it_gives_the_prompt(self):
        """Every cut of the line but the whole one is no prompt"""
        whole = json.dumps('cut short') + '\n'
        for n in (0, 1, len(whole) - 1, len(whole)):
            self.setUp()
            p = subprocess.Popen(['python3', '-B', REPO/'fleet/t3_spawn.py', 'launch', '--cwd',
                                  self.repo, '--name', self.n], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True, env=self.server.env)
            self.assertTrue(p.stdout.readline().startswith('0'))
            p.communicate(whole[:n], timeout=30)
            whole_line = n == len(whole)
            self.assertEqual(len(self.threads()), whole_line, n)
        self.assertTrue(wait_until(lambda: self.told('cut short') == 1))


class Notice(Spawn):
    def log(self):
        path = self.home/'wz.log'
        return path.read_text() if path.exists() else ''

    def watchers(self):
        """This suite's own: others run at the same time"""
        n = 0
        for path in Path('/proc').glob('[0-9]*/cmdline'):
            try:
                n += (b't3_spawn.py\0watch' in path.read_bytes() and
                      f'HOME={self.home}\0'.encode() in (path.parent/'environ').read_bytes())
            except OSError:
                pass
        return n

    def left(self):
        return list((self.home/'.claude/fleet/t3-finish').glob('*.json'))

    def test_told_once_by_one_watcher_that_then_goes(self):
        for i in range(3):
            self.spawn('--t3', prompt=f'run sleep {8 - i}; echo done{i}',
                       CLAUDE_CODE_SESSION_ID=PARENT)
            self.n += 'x'
        self.assertTrue(wait_until(lambda: self.watchers() == 1, 20))
        self.assertTrue(wait_until(lambda: not self.left(), 90))
        for i in range(3):
            self.assertEqual(self.log().count(f'done{i}'), 1, self.log())
        self.assertIn(f'send --later {PARENT} [from a-', self.log())
        self.assertTrue(wait_until(lambda: not self.watchers(), 10))

    def test_a_t3_starter_gets_a_turn(self):
        t = self.server.start('hello', 'Starter')
        self.assertTrue(wait_until(lambda: t.runs and not t.active()))
        self.spawn('--t3', prompt='ping?', T3CODE_THREAD_ID=t.id, CLAUDE_CODE_SESSION_ID=PARENT)
        want = f'[from {self.n}] finished with a question: Echo: ping?'
        self.assertTrue(wait_until(lambda: want in self.server.prompts(), 15))
        self.assertEqual((self.log(), self.told(want)), ('', 1))

    def test_a_follow_up_read_in_a_turn_is_told_too(self):
        """In a turn its starter did not give it, and still once only"""
        self.spawn('--t3', prompt='hello', CLAUDE_CODE_SESSION_ID=PARENT)
        self.assertTrue(wait_until(lambda: self.log() and not self.left(), 90))
        t = self.server.watch(self.threads()[0]['id'])
        with t3_link.asking() as t3:
            t3.client.command('message.dispatch', 'x:' + t.id, threadId=t.id, messageId='mine',
                              text='slower', attachments=[],
                              dispatchMode={'type': 'queue_after_active'}, createdBy='user',
                              creationSource='web')
        self.assertTrue(wait_until(t.active, 10))
        with mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': PARENT}):
            for text in ('one more', 'and another'):
                self.assertIn('the turn it is on', t3_link.deliver(t.id, '-', text, now=True))
                self.assertEqual(len(self.left()), 1)
            self.assertIn('next turn', t3_link.deliver(t.id, '-', '/compact', now=True))
        self.assertTrue(wait_until(lambda: not self.left(), 120))
        # The first, the one with both follow-ups, and the command as a turn of its own
        self.assertEqual(self.log().count(f'[from {self.n}]'), 3, self.log())

    def test_through_a_t3_restart(self):
        self.spawn('--t3', prompt='slow', CLAUDE_CODE_SESSION_ID=PARENT)
        time.sleep(1)
        self.server.down()
        time.sleep(1)
        self.server.up()
        self.assertTrue(wait_until(lambda: not self.left(), 90))
        self.assertEqual(self.log().count(f'[from {self.n}]'), 1, self.log())

    def test_gives_up_with_a_toast(self):
        note = {'message': 'm', 'thread': 't', 'name': 'n', 'parent': {'kind': 'native', 'id': 'x'},
                'at': 0}
        path = self.home/'note.json'
        path.write_text('{}')
        t3, seen, failed = mock.Mock(shell=mock.Mock(threads={})), {}, {}
        with mock.patch.object(t3_spawn, 'outcome', lambda *a: 'finished'), \
                mock.patch.object(t3_spawn, 'tell', lambda *a: False), \
                mock.patch.object(t3_spawn, 'AGAIN', 0), \
                mock.patch.object(t3_spawn, 'toast') as toast:
            for i in range(t3_spawn.TRIES):
                self.assertTrue(path.exists())
                t3_spawn.step(t3, path, note, seen, failed)
        self.assertFalse(path.exists())
        toast.assert_called_once()


if __name__ == '__main__':
    enter()
    unittest.main()
