"""Run with python3 -B tests/t3_move.py [Hook|Moves|Real]. A T3 agent whose account is full goes on
on the other. Hook: scratch HOME. Moves: an isolated T3 with the fake claude, about 40s a test.
Real: the same with the real Claude Code and the hooks, its model a script on loopback"""
import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO/'tests'), str(REPO/'fleet')]
from t3_guard import Scratch, put  # noqa: E402
from t3_server import Server, enter, new_id, wait_until  # noqa: E402
import t3_spawn  # noqa: E402

NOW = int(time.time())
WORK = 'claudeAgent_work'
TOOLS = ('cc-account', 'cc-codex', 'cc-roster', 'cc-colour', 'cc-t3', 'cc-handover', 'cc-note', 'ccx')
LIMITS = 'work * 5h 99 90\npersonal * 5h 100 95\nwork * fallback personal\n'


def used(cc, account, five, gone=0.5, week=5):
    put(cc/('cache/rate-limits' + ('' if account == 'personal' else f'-{account}')), '\t'.join(map(
        str, (int(time.time()), five, int(time.time() + 18000*(1 - gone)), week, NOW + 300000, '-'))) + '\n')


def homes(home):
    cc = home/'.claude'
    put(cc/'accounts', f'personal {cc} a@example.invalid *\nwork {home}/.claude-work b@example.invalid\n')
    put(cc/'account-limits', LIMITS)
    (cc/'cache/limits').mkdir(parents=True, exist_ok=True)
    return cc


class Hook(Scratch):
    def setUp(self):
        super().setUp()
        homes(self.home)
        (self.bin/'cc-account').symlink_to(REPO/'bin/cc-account')
        put(self.bin/'wz', '#!/bin/sh\necho "$@" >>"$HOME/toasts"\n', 0o755)
        # Only what the hook decides: the mover is planted
        self.tree = self.home/'tree'
        for name in ('hooks/cc-limits.sh', 'hooks/cc-compact-guide.sh'):
            put(self.tree/name, (REPO/name).read_text(), 0o755)
        put(self.tree/'fleet/t3_move.py', 'import json, os, sys\n'
            'open(os.environ["HOME"] + "/asks", "a").write(json.dumps(sys.argv[2:] + [sys.stdin.read()])'
            ' + "\\n")\nprint("waits" if sys.argv[5] == "-" else "goes")\nsys.exit(os.path.exists(os.environ["HOME"] + "/refuse"))\n')

    def hook(self, kind, payload=None, file='cc-limits.sh', **env):
        r = subprocess.run([self.tree/'hooks'/file, kind], text=True, capture_output=True,
                           input=json.dumps(dict(session_id=self.sid, **payload or {})), env={
                               **self.env, 'CLAUDE_CODE_ENTRYPOINT': 't3-code', 'T3CODE_THREAD_ID':
                               'thread:x', 'CLAUDE_CONFIG_DIR': f'{self.home}/.claude-work', **env})
        self.assertEqual((r.returncode, r.stderr), (0, ''))
        time.sleep(0.1)
        return r.stdout

    def asks(self):
        p = self.home/'asks'
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def at(self, work, personal=10, gone=0.5):
        used(self.cc, 'work', work, gone)
        used(self.cc, 'personal', personal, gone)

    def test_a_tool_at_the_cap_is_asked_about_once(self):
        self.at(99)
        for _ in range(3):
            said = json.loads(self.hook('tool', dict(tool_name='Bash')))['hookSpecificOutput']
            self.assertEqual(said['permissionDecision'], 'deny')
            self.assertIn('go on on personal', said['permissionDecisionReason'])
        self.assertEqual(self.asks(), [['tool', 'hard', 'work', 'personal', self.sid, '']])
        self.assertEqual(len((self.home/'toasts').read_text().splitlines()), 1)
        self.assertEqual(self.hook('tool', dict(tool_name='TaskStop')), '')

    def test_each_prompt_is_kept(self):
        self.at(99)
        for text in ('first "quoted"\nline', 'second', '<task-notification>done'):
            self.assertIn('"decision":"block"', self.hook('prompt', dict(prompt=text)))
        self.assertEqual([a[-1] for a in self.asks()],
                         ['first "quoted"\nline', 'second', '<task-notification>done'])

    def test_a_prompt_at_the_warning_but_no_tool_and_no_notice(self):
        self.at(92)
        self.assertEqual(self.hook('tool', dict(tool_name='Bash')), '')
        self.assertEqual(self.hook('prompt', dict(prompt='<task-notification>x')), '')
        self.assertIn('block', self.hook('prompt', dict(prompt='go')))
        self.assertEqual(self.asks(), [['prompt', 'soft', 'work', 'personal', self.sid, 'go']])

    def test_right_after_a_compaction_past_the_target(self):
        self.at(75)
        self.assertEqual(self.hook('tool', dict(tool_name='Bash')), '')
        self.hook('', file='cc-compact-guide.sh')
        self.assertEqual(self.hook('tool', dict(agent_id='a1')), '')
        self.assertIn('deny', self.hook('tool', dict(tool_name='Bash')))
        # Or what it starts now ends with the move
        self.assertIn('go on on personal', self.hook('tool', dict(tool_name='Bash')))
        self.assertEqual(self.hook('tool', dict(tool_name='TaskStop')), '')
        (self.cc/f'cache/limits/moving-{self.sid}').unlink()
        self.assertEqual(self.hook('tool', dict(tool_name='Bash')), '')
        self.assertEqual([a[:2] for a in self.asks()], [['tool', 'soft']])
        self.at(65)
        self.hook('', file='cc-compact-guide.sh')
        self.assertEqual(self.hook('tool', dict(tool_name='Bash')), '')

    def test_nowhere_to_go_it_waits(self):
        for work, personal, gone in ((99, 100, .5), (99, 75, .5), (99, 25, 0)):
            self.at(work, personal, gone)
            self.assertIn('is kept and goes out', self.hook('prompt', dict(prompt='x')))
        self.assertIn('go on by yourself', self.hook('tool', dict(tool_name='Bash')))
        self.assertEqual(self.hook('tool', dict(tool_name='TaskStop')), '')
        self.assertEqual([a[3] for a in self.asks()], ['-'] * 4)
        self.at(92, 96, 1)
        self.assertEqual(self.hook('prompt', dict(prompt='x')), '')

    def test_a_full_week_is_a_full_account(self):
        used(self.cc, 'work', 10, week=100)
        put(self.cc/'account-limits', LIMITS + 'work * 7d 100 95\n')
        self.assertIn('go on on personal', self.hook('tool', dict(tool_name='Bash')))

    def test_a_line_for_handovers_only(self):
        """A T3 agent goes, a native session is not resumed there with all it has"""
        put(self.cc/'account-limits', LIMITS.replace('fallback personal', 'fallback personal handover'))
        self.at(99)
        self.assertIn('go on on personal', self.hook('tool', dict(tool_name='Bash')))
        self.assertIn('stop and tell Jacob', self.hook(
            'tool', dict(tool_name='Bash'), CLAUDE_CODE_ENTRYPOINT='cli'))
        def env(*new):
            return subprocess.run([self.bin/'cc-account', 'env', *new, '--cwd', self.home], env=self.env,
                                  text=True, capture_output=True).stdout
        put(self.cc/'accounts', (self.cc/'accounts').read_text())
        folder = {'personal': 0, 'work': 0}
        for account in folder:
            used(self.cc, account, 100)
        self.assertEqual(env(), env('--new'))
        put(self.cc/'account-limits', 'work * 5h 99\npersonal * 5h 100\nwork * fallback personal handover\n'
            'personal * fallback work handover\n')
        self.at(10, 100)
        a = env(), env('--new')
        self.at(99, 10)
        b = env(), env('--new')
        # Only the new one leaves the account of the folder
        self.assertEqual(a[0], b[0])
        self.assertEqual([x == y for x, y in (a, b)].count(False), 1)
        put(self.cc/'account-limits', LIMITS)
        self.at(99)
        (self.cc/'cache/limits').mkdir(parents=True, exist_ok=True)
        self.assertNotIn('stop and tell Jacob', self.hook(
            'tool', dict(tool_name='Bash'), CLAUDE_CODE_ENTRYPOINT='cli'))

    def test_refused_by_the_mover_all_is_as_before(self):
        (self.home/'refuse').touch()
        self.at(99)
        self.assertIn('stop and tell Jacob', self.hook('tool', dict(tool_name='Bash')))
        self.at(92)
        self.assertEqual(self.hook('prompt', dict(prompt='x')), '')

    def test_a_terminal_session_is_left_to_the_switch(self):
        self.at(92)
        self.assertEqual(self.hook('prompt', dict(prompt='x'), CLAUDE_CODE_ENTRYPOINT='cli'), '')
        self.assertEqual(self.asks(), [])

    def test_a_turn_that_died_on_the_limit(self):
        self.at(97)
        self.hook('failed', dict(error='rate_limit', last_assistant_message="You've hit your 5-hour limit"))
        self.hook('failed', dict(error='rate_limit', last_assistant_message='Slow down'))
        self.assertEqual([a[:2] for a in self.asks()], [['unseen', 'hard']])
        put(self.cc/'account-limits', LIMITS + 'work * 7d 100 95\n')
        transcript = self.home/'t.jsonl'
        for kind, said in (('five_hour', 'failed'), ('seven_day', 'failed'), ('seven_day_opus', 'unseen')):
            self.at(60)
            transcript.write_text(json.dumps(dict(
                isApiErrorMessage=True, apiError='usage_limit_reached', apiErrorParams=dict(rate_limit_info=dict(
                    rateLimitType=kind, resetsAt=NOW + 9000))), separators=(',', ':')) + '\n')
            self.hook('failed', dict(error='rate_limit', transcript_path=str(transcript)))
            self.assertEqual(self.asks()[-1][:2], [said, 'hard'])

    def test_where_to(self):
        def to(want='hard'):
            return subprocess.run([self.bin/'cc-account', 'move-to', 'work', self.home, want], env=self.env,
                                  text=True, capture_output=True).stdout.strip()
        self.at(99)
        self.assertEqual(to(), 'personal')
        self.at(92)
        self.assertEqual((to(), to('soft')), ('stay', 'personal'))
        self.at(99, 100)
        self.assertEqual(to(), '')
        # No fallback of its own, and full
        self.assertEqual(subprocess.run([self.bin/'cc-account', 'move-to', 'personal', self.home], env=self.env,
                                        text=True, capture_output=True).stdout, '\n')


class Lab(Server):
    """Two accounts, and the fleet's own commands"""

    def __init__(self, claude=False):
        super().__init__(claude)
        self.cc = homes(self.home)
        (self.cc/'bin').mkdir()
        for name in TOOLS:
            (self.cc/'bin'/name).symlink_to(REPO/'bin'/name)
        for name in ('wz', 'wzcli'):
            put(self.cc/'bin'/name, '#!/bin/sh\n[ "$1" = notify ] && echo "$@" >>"$HOME/toasts"\nexit 0\n', 0o755)
        for name in ('projects', 'sessions'):
            (self.cc/name).mkdir(exist_ok=True)
        put(self.cc/'settings.json', {'permissions': {'allow': ['Bash']}, 'hooks': {
            event: [{'hooks': [{'type': 'command', 'command': f'{REPO}/hooks/cc-limits.sh {arg}'}]}]
            for event, arg in (('UserPromptSubmit', 'prompt'), ('PreToolUse', 'tool'),
                               ('StopFailure', 'failed'))}})
        subprocess.run([self.cc/'bin/cc-account', 'link'], stdout=subprocess.DEVNULL)
        put(self.base/'userdata/settings.json', {'providerInstances': {
            'claudeAgent': {'driver': 'claudeAgent', 'enabled': True},
            WORK: {'driver': 'claudeAgent', 'enabled': True,
                   'config': {'homePath': f'{self.home}/.claude-work'}}}})
        assert wait_until(lambda: any(
            p['instanceId'] == WORK and p.get('status') == 'ready'
            for p in self.client.call('server.getConfig', {})['providers']), 40, .3)
        self.fill(10)

    def fill(self, work, personal=10):
        used(self.cc, 'work', work)
        used(self.cc, 'personal', personal)

    def on_work(self, text, title):
        got = self.client.call('orchestration.launchThread', {
            'commandId': new_id(), 'projectId': self.project, 'title': title, 'creationSource': 'web',
            'modelSelection': {'instanceId': WORK, 'model': 'claude-opus-5-6'}, 'interactionMode':
            'default', 'runtimeMode': 'approval-required' if self.claude else 'full-access',
            'workspaceStrategy': {'type': 'root'},
            'initialMessage': {'messageId': new_id(), 'text': text, 'attachments': []}})
        return self.watch(got['threadId'])

    def put(self, t, text):
        from t3_client import message
        mid = new_id()
        message(self.client, t.id, mid, text, mid)
        return mid

    def at(self, t):
        """(account's provider, session, status) of each turn that began"""
        def of(r):
            p = t.providerThreads.get(r.get('providerThreadId')) or {}
            return p.get('providerInstanceId'), (p.get('nativeThreadRef') or {}).get('nativeId'), r['status']
        return [of(r) for r in sorted(t.runs.values(), key=lambda r: (r.get('startedAt') or '~', r['ordinal']))]

    def rest(self, t, runs, timeout=40):
        ok = wait_until(lambda: len(t.runs) >= runs and not t.active() and not t.queued(), timeout, .1)
        assert ok, (self.at(t), (self.home/'toasts').read_text() if (self.home/'toasts').exists() else '',
                    self.log())

    def log(self):
        p = self.cc/'fleet/t3-move/log'
        return p.read_text()[-3000:] if p.exists() else ''


class Case(unittest.TestCase):
    claude = False

    @classmethod
    def setUpClass(cls):
        if cls.claude and not os.environ.get('T3_TEST_CLAUDE'):
            raise unittest.SkipTest('no Claude Code here')
        cls.lab = Lab(cls.claude)
        cls.addClassCleanup(cls.lab.close)

    def setUp(self):
        self.lab.fill(10)
        (self.lab.home/'toasts').unlink(missing_ok=True)

    def start(self, title):
        t = self.lab.on_work('hello', title)
        self.lab.rest(t, 1)
        return t

    def ask(self, t, kind='prompt', text='', want='hard', sid=None):
        r = subprocess.run([sys.executable, '-B', REPO/'fleet/t3_move.py', 'ask', kind, want, 'work',
                            'personal', sid or t.sid()], input=text, text=True, capture_output=True,
                           env={**os.environ, 'T3CODE_THREAD_ID': t.id})
        return r.stderr.strip()

    def texts(self, t):
        return [t.messages[r['userMessageId']]['text'] for r in sorted(
            t.runs.values(), key=lambda r: (r.get('startedAt') or '~', r['ordinal']))]

    def place(self, t):
        return self.lab.cc/'fleet/t3-move'/re.sub(r'\W', '-', t.id)


class Moves(Case):
    def test_a_blocked_message_is_the_first_on_the_other_account(self):
        lab, t = self.lab, self.start('Blocked')
        old = t.sid()
        lab.fill(99)
        self.assertEqual(self.ask(t, text='do the thing'), '')
        lab.rest(t, 2)
        runs = lab.at(t)
        self.assertEqual([r[0] for r in runs], [WORK, 'claudeAgent'])
        self.assertNotEqual(runs[1][1], old)
        text = self.texts(t)[1]
        self.assertTrue(text.startswith('[from the fleet] The account work'))
        self.assertTrue(text.endswith('word for word:\n\ndo the thing'))
        self.assertNotIn('Context handoff', lab.prompts(t.sid())[0])
        self.assertEqual(t.thread['title'], 'Blocked')
        self.assertFalse((self.place(t)/'sending.json').exists())
        self.assertEqual(self.lab_back(t), 'waits')

    def lab_back(self, t):
        """To another account than the one it went to, in the same window. Nothing is started"""
        p = self.place(t)/'state.json'
        was = p.read_text()
        p.write_text(json.dumps(dict(json.loads(was), to='work')))
        r = subprocess.run([sys.executable, '-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); '
                            'import t3_move as m; m.detached = lambda *a: None; '
                            'm.ask("prompt", "hard", "work", "personal", sys.argv[2], "x")', REPO/'fleet',
                            t.sid()], text=True, capture_output=True, env={**os.environ, 'T3CODE_THREAD_ID': t.id})
        p.write_text(was)
        (self.place(t)/'asks').write_text('')
        return r.stdout.strip() or r.stderr

    def test_both_full_then_room(self):
        lab, t = self.lab, self.start('Waits')
        lab.fill(99, 100)
        self.assertEqual(self.ask(t, text='later'), '')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        self.assertEqual(self.ask(t, text='and this'), '')
        time.sleep(3)
        self.assertEqual(len(t.runs), 1)
        lab.fill(99, 5)
        # As a restart does. The watcher looks once a minute, but at once when it starts
        self.assertTrue(self.kill_watcher())
        subprocess.run([sys.executable, '-B', REPO/'fleet/t3_move.py', 'again'])
        lab.rest(t, 2)
        self.assertEqual(lab.at(t)[1][0], 'claudeAgent')
        self.assertRegex(self.texts(t)[1], r'(?s)1 of 2 ---\nlater\n.*2 of 2 ---\nand this$')
        self.assertFalse((self.place(t)/'parked').exists())

    def kill_watcher(self):
        """The lab's own, never the live one. A second may just be finding the first at it"""
        ended = False
        for p in Path('/proc').glob('[0-9]*'):
            try:
                if b't3_move.py\0watch\0' in (p/'cmdline').read_bytes() and \
                        f'HOME={self.lab.home}\0'.encode() in (p/'environ').read_bytes():
                    os.kill(int(p.name), 9)
                    ended = True
            except OSError:
                pass
        return ended

    def run_with(self, change, t):
        subprocess.run([sys.executable, '-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); '
                        f'import t3_move as m; {change}; m.run(sys.argv[2])', REPO/'fleet', t.id], timeout=60)

    def test_it_was_given_room_by_hand_meanwhile(self):
        lab, t = self.lab, self.start('By hand')
        old = t.sid()
        lab.fill(99, 100)
        self.ask(t, 'tool')
        self.ask(t, text='later')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        lab.put(t, 'go on')
        lab.rest(t, 2)
        self.run_with('m.PASSED = 0', t)
        lab.rest(t, 3)
        self.assertEqual(self.texts(t)[2], 'later')
        self.assertEqual((lab.at(t)[2][0], t.sid()), (WORK, old))

    def promise(self, t, mid):
        p = t3_spawn.pending()/f'{mid}.json'
        t3_spawn.write(p, dict(thread=t.id, message=mid, name='x', at=time.time(),
                               parent=dict(kind='native', id='starter')))

    def test_who_waits_hears_of_it_though_it_went_on_by_hand(self):
        """And what was kept is not put into it days later"""
        lab, t = self.lab, self.start('Starter')
        mid = lab.put(t, 'job')
        lab.rest(t, 2)
        self.promise(t, mid)
        lab.fill(99, 100)
        self.ask(t, 'tool')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        self.assertTrue(list(self.place(t).glob('promise-*')))
        by_hand = lab.put(t, 'by hand')
        lab.rest(t, 3)
        self.run_with('m.PASSED = 0; m.t3_spawn.start_watch = lambda: None', t)
        self.assertFalse(list(self.place(t).glob('promise-*')))
        self.assertTrue((t3_spawn.pending()/f'{by_hand}.json').exists())
        self.ask(t, text='old question')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        lab.put(t, 'by hand again')
        lab.rest(t, 4)
        self.run_with('m.PASSED = 0; r = m.time.time; m.time.time = lambda: r() + 2*86400', t)
        time.sleep(2)
        self.assertEqual(len(t.runs), 4)
        self.assertIn('old question', next(self.place(t).glob('left-*')).read_text())

    def asks_of(self, t):
        return (self.place(t)/'asks').read_text()

    def test_set_back_by_hand_and_cut_again(self):
        lab, t = self.lab, self.start('Set back')
        lab.fill(75)
        self.ask(t, text='x', want='soft')
        lab.rest(t, 2)
        lab.client.set_model(t.id, dict(t.thread['modelSelection'], instanceId=WORK))
        lab.put(t, 'job')
        lab.rest(t, 3)
        lab.fill(99)
        self.ask(t, 'tool')
        lab.rest(t, 4)
        self.assertEqual(lab.at(t)[3][0], 'claudeAgent')
        self.assertNotEqual(lab.at(t)[3][1], lab.at(t)[1][1])
        self.assertIn('cut short', self.texts(t)[3])

    def test_a_thread_kept_on_its_account(self):
        lab, t = self.lab, self.start('Kept here')
        subprocess.run([sys.executable, '-B', REPO/'fleet/t3_move.py', 'stay', t.id], check=True)
        lab.fill(92)
        self.assertIn('nowhere to go', self.ask(t, text='x', want='soft'))
        lab.fill(99)
        self.ask(t, text='later')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        self.run_with('pass', t)
        self.assertEqual(len(t.runs), 1)
        lab.fill(3)
        self.run_with('pass', t)
        lab.rest(t, 2)
        self.assertEqual((lab.at(t)[1][0], self.texts(t)[1]), (WORK, 'later'))

    def test_esc_stays_stopped(self):
        lab, t = self.lab, self.start('Esc')
        lab.put(t, 'slower')
        self.assertTrue(wait_until(lambda: t.active() and t.active()['status'] == 'running', 20))
        lab.fill(99, 100)
        self.ask(t, 'tool')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        lab.client.command('run.interrupt', threadId=t.id, runId=t.active()['id'])
        self.assertTrue(wait_until(lambda: not t.active(), 20))
        lab.fill(10)
        self.run_with('pass', t)
        time.sleep(2)
        self.assertEqual((len(t.runs), self.asks_of(t)), (2, ''))

    def test_a_limit_nobody_can_read(self):
        """It died though the figures show room: away if there is room, else it waits, and the
        words that died with a fresh session are given again"""
        lab, t = self.lab, self.start('Unread')
        first = t.sid()
        lab.fill(60)
        self.ask(t, 'unseen', text='')
        lab.rest(t, 2)
        self.assertEqual(lab.at(t)[1][0], 'claudeAgent')
        for i in range(3):
            subprocess.run([sys.executable, '-B', REPO/'fleet/t3_move.py', 'ask', 'unseen', 'hard',
                            'personal', '-', t.sid()], input='', text=True,
                           env={**os.environ, 'T3CODE_THREAD_ID': t.id})
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        time.sleep(4)
        self.assertEqual(len(t.runs), 2)
        self.run_with('m.UNSEEN = 0; m.t3_safety.CACHE_TTL = 0', t)
        lab.rest(t, 3)
        self.assertEqual(lab.at(t)[2][0], 'claudeAgent')
        self.assertEqual(json.loads((self.place(t)/'state.json').read_text())['sid'], first)

    def test_what_esc_holds_is_not_let_go(self):
        lab, t = self.lab, self.start('Held')
        lab.fill(99, 100)
        self.ask(t, text='kept')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        lab.put(t, 'slower')
        self.assertTrue(wait_until(lambda: t.active() and t.active()['status'] == 'running', 20))
        lab.put(t, 'held by esc')
        self.assertTrue(wait_until(t.queued, 20))
        lab.client.command('run.interrupt', threadId=t.id, runId=t.active()['id'], holdQueue=True)
        self.assertTrue(wait_until(lambda: not t.active(), 20))
        self.assertTrue(wait_until(lambda: any(r.get('queueHeld') for r in t.queued()), 10), t.runs)
        self.run_with('m.PASSED = 0', t)
        time.sleep(3)
        self.assertTrue(any(r.get('queueHeld') for r in t.queued()))
        self.assertIn('kept', next(self.place(t).glob('left-*')).read_text())

    def test_a_turn_begun_by_hand_just_now_is_waited_for(self):
        lab, t = self.lab, self.start('Just now')
        old = t.sid()
        lab.fill(99, 100)
        self.ask(t, 'tool')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        lab.fill(10)
        lab.put(t, 'by hand')
        lab.rest(t, 2)
        self.run_with('m.PASSED = 6; m.t3_safety.CACHE_TTL = 0', t)
        time.sleep(2)
        self.assertEqual((len(t.runs), t.sid()), (2, old))

    def test_at_the_warning_with_no_provider_there_it_stays(self):
        lab, t = self.lab, self.start('No provider')
        lab.fill(92)
        p = self.place(t)
        self.ask(t, text='go', want='soft')
        lab.rest(t, 2)
        self.assertEqual(lab.at(t)[1][0], 'claudeAgent')
        t = self.start('No provider 2')
        p = self.place(t)
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import t3_move as m; m.detached = lambda *a: '
                'None; m.ask("prompt", "soft", "work", "personal", sys.argv[2], "go")')
        subprocess.run([sys.executable, '-B', '-c', code, REPO/'fleet', t.sid()], input='', text=True,
                       env={**os.environ, 'T3CODE_THREAD_ID': t.id}, check=True)
        self.run_with('m.selection = lambda *a: m.check(False, "none")', t)
        lab.rest(t, 2)
        self.assertEqual((lab.at(t)[1][0], self.texts(t)[1]), (WORK, 'go'))
        self.assertFalse(list(p.glob('left-*')))

    def test_cold_by_the_time_it_has_room(self):
        lab, t = self.lab, self.start('Cold')
        old = t.sid()
        lab.fill(99, 100)
        self.assertEqual(self.ask(t, 'tool'), '')
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 20))
        lab.fill(3, 100)
        self.run_with('m.t3_safety.CACHE_TTL = 0', t)
        lab.rest(t, 2)
        self.assertEqual(lab.at(t)[1][0], WORK)
        self.assertNotEqual(t.sid(), old)
        self.assertIn('has room again', self.texts(t)[1])

    def test_cut_in_mid_turn_with_messages_waiting(self):
        lab, t = self.lab, self.start('Cut')
        lab.put(t, 'slow')
        self.assertTrue(wait_until(lambda: t.active() and t.active()['status'] == 'running'))
        lab.put(t, 'q1')
        lab.put(t, 'q2')
        lab.fill(99)
        self.assertEqual(self.ask(t, 'tool'), '')
        lab.rest(t, 5)
        self.assertEqual([r[0] for r in lab.at(t)], [WORK]*2 + ['claudeAgent']*3)
        self.assertEqual(len({r[1] for r in lab.at(t)}), 2)
        texts = self.texts(t)
        self.assertIn('carry on where it stopped', texts[2])
        self.assertEqual(texts[3:], ['q1', 'q2'])

    def test_back_to_an_account_it_had_reads_nothing_old(self):
        lab, t = self.lab, self.start('Back')
        lab.client.set_model(t.id, dict(t.thread['modelSelection'], instanceId='claudeAgent'))
        lab.put(t, 'there')
        lab.rest(t, 2)
        lab.client.set_model(t.id, dict(t.thread['modelSelection'], instanceId=WORK))
        lab.put(t, 'here again')
        lab.rest(t, 3)
        had = {r[1] for r in lab.at(t)}
        lab.fill(99)
        self.assertEqual(self.ask(t, text='go'), '')
        lab.rest(t, 4)
        self.assertEqual(lab.at(t)[3][0], 'claudeAgent')
        self.assertNotIn(lab.at(t)[3][1], had)

    def test_room_again_before_it_went(self):
        lab, t = self.lab, self.start('Stays')
        self.assertEqual(self.ask(t, text='go'), '')
        lab.rest(t, 2)
        self.assertEqual([r[0] for r in lab.at(t)], [WORK]*2)
        self.assertEqual(self.texts(t)[1], 'go')
        self.assertIn('just now', self.ask(t, text='x', want='soft'))

    def test_killed_in_between_it_goes_out_once(self):
        lab, t = self.lab, self.start('Killed')
        lab.fill(99)
        p = self.place(t)
        env = {**os.environ, 'T3CODE_THREAD_ID': t.id}
        code = ('import sys, os, json; sys.path.insert(0, sys.argv[1]); import t3_move as m; '
                'm.t3_spawn.outlive = lambda *a, **k: None; '
                'm.ask("prompt", "hard", "work", "personal", sys.argv[2], "once"); '
                'give = m.give; m.give = lambda *a: (give(*a), os._exit(9)); m.run(sys.argv[3])')
        r = subprocess.run([sys.executable, '-B', '-c', code, REPO/'fleet', t.sid(), t.id], env=env)
        self.assertEqual(r.returncode, 9)
        self.assertTrue((p/'sending.json').exists())
        subprocess.run([sys.executable, '-B', REPO/'fleet/t3_move.py', 'run', t.id], env=env, check=True)
        lab.rest(t, 2)
        time.sleep(1)
        self.assertEqual(len(t.runs), 2)
        self.assertEqual((p/'asks').read_text(), '')

    def test_what_cannot_go_is_kept_and_told(self):
        lab, t = self.lab, self.start('Held')
        lab.fill(99)
        put(lab.cc/'fleet/hold'/t.sid(), 'x')
        self.assertEqual(self.ask(t, text='keep me'), '')
        self.assertTrue(wait_until(lambda: (lab.home/'toasts').exists(), 20))
        self.assertIn('could not change account', (lab.home/'toasts').read_text())
        self.assertIn('keep me', next(self.place(t).glob('left-*')).read_text())
        self.assertEqual(len(t.runs), 1)

    def test_switched_off(self):
        t = self.start('Off')
        put(self.lab.home/'.config/wezterm/t3-move', 'off\n')
        self.addCleanup((self.lab.home/'.config/wezterm/t3-move').unlink)
        self.assertIn('switched off', self.ask(t, text='x'))


class Real(Case):
    claude = True

    def call(self, *commands, **more):
        return 'call ' + json.dumps([['Bash', dict(command=c, description='Test', **more)] for c in commands])

    def results(self, t):
        """T3 leaves what a command said out of a subscription"""
        path = next((self.lab.cc/'projects').glob(f'*/{t.sid()}.jsonl'))
        blocks = [b for x in path.read_text().splitlines() if (r := json.loads(x)).get('type') == 'user'
                  and isinstance(r['message']['content'], list) for b in r['message']['content']]
        return [b['content'] if isinstance(b['content'], str) else b['content'][0]['text']
                for b in blocks if b.get('type') == 'tool_result']

    def test_the_hooks_move_it_in_mid_turn_and_it_reads_its_notes(self):
        lab, t = self.lab, self.start('Whole')
        old = t.sid()
        lab.put(t, self.call('echo before-the-cap'))
        lab.rest(t, 2)
        lab.fill(99)
        lab.put(t, self.call('echo never-run'))
        lab.rest(t, 4)
        self.assertEqual([r[0] for r in lab.at(t)][-1], 'claudeAgent')
        self.assertNotEqual(t.sid(), old)
        n = len(t.runs)
        lab.put(t, self.call('~/.claude/bin/cc-account moved'))
        lab.rest(t, n + 1)
        said = self.results(t)[-1]
        self.assertIn('# Your notes, whole, from before work was full and you went on to personal', said)

        self.assertIn('echo before-the-cap', said)

    def test_the_move_itself_is_blocked_and_its_notes_stay(self):
        """The other account filled up before the turn began"""
        lab, t = self.lab, self.start('Blocked')
        first = t.sid()
        lab.put(t, self.call('echo work-done'))
        lab.rest(t, 2)
        lab.fill(99, 100)
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import t3_move as m; m.detached = lambda *a: '
                'None; m.ask("prompt", "hard", "work", "personal", sys.argv[2], "the job"); '
                'm.room = lambda *a: "personal"; m.run(sys.argv[3])')
        subprocess.run([sys.executable, '-B', '-c', code, REPO/'fleet', first, t.id], check=True, input='',
                       text=True, env={**os.environ, 'T3CODE_THREAD_ID': t.id}, stdout=subprocess.DEVNULL)
        self.assertTrue(wait_until((self.place(t)/'parked').exists, 30))
        lab.fill(99, 5)
        subprocess.run([sys.executable, '-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import '
                        't3_move as m; m.t3_safety.CACHE_TTL = 0; m.run(sys.argv[2])', REPO/'fleet', t.id])
        lab.rest(t, 4)
        self.assertEqual(self.texts(t)[-1].count('[from the fleet]'), 1)
        self.assertTrue(self.texts(t)[-1].endswith('the job'))
        said = subprocess.run([lab.cc/'bin/cc-account', 'moved'], text=True, capture_output=True, env={
            **os.environ, 'T3CODE_THREAD_ID': t.id, 'CLAUDE_CODE_SESSION_ID': t.sid()}).stdout
        self.assertIn('echo work-done', said)

    def test_a_build_in_the_background_ends_first(self):
        lab, t = self.lab, self.start('Build')
        lab.put(t, self.call('sleep 12; touch $HOME/built', run_in_background=True))
        lab.rest(t, 2)
        self.assertTrue(t.in_background())
        lab.fill(99)
        lab.put(t, 'go on')
        time.sleep(4)
        self.assertEqual({r[0] for r in lab.at(t)}, {WORK})
        self.assertTrue(wait_until(lambda: lab.at(t)[-1][0] == 'claudeAgent', 40, .2), (lab.at(t), lab.log()))
        self.assertTrue((lab.home/'built').exists())
        lab.rest(t, 4)
        self.assertEqual(sum('go on' in x.split('word for word')[-1] for x in self.texts(t)
                             if x.startswith('[from the fleet]')), 1)


if __name__ == '__main__':
    if not any(a.startswith('Hook') for a in sys.argv[1:]):
        enter()
    unittest.main()
