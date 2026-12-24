"""Run with python3 tests/t3_limits.py [Logs|Hook|Live]. Limits of T3's Claude agents. Scratch
HOME and made-up logs; Live is one isolated T3 with the fake claude (Linux)"""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO/'tests'), str(REPO/'fleet')]
from t3_guard import Scratch, put  # noqa: E402

NOW = int(time.time())
R5, R7 = NOW + 9000, NOW + 300000
SECRET = 'text-of-a-message'


def stamp(at):
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(at)) + '.500Z'


def line(at, payload, instance='claudeAgent_work', thread='a'):
    return f'[{stamp(at)}] NTIVE: ' + json.dumps({
        'provider': 'claudeAgent', 'protocol': 'claude-agent-sdk.query', 'kind': 'protocol',
        'providerSessionId': f'provider-session:provider-instance:{instance}:thread:{thread}:1',
        'event': {'direction': 'incoming', 'stage': 'decoded', 'payload': payload}},
        separators=(',', ':')) + '\n'


def limits(at, five, week, r5=R5, r7=R7, **where):
    return line(at, {'type': 'rate_limit_event', 'rate_limit_info': {
        'status': 'allowed', 'resetsAt': r5, 'rateLimitType': 'five_hour', 'unifiedWindows': {
            'five_hour': {'utilization': five, 'resetsAt': r5},
            'seven_day': {'utilization': week, 'resetsAt': r7}}}}, **where)


def reply(at, model='claude-opus-5-6', **where):
    return line(at, {'type': 'assistant', 'message': {
        'model': model, 'content': [{'type': 'text', 'text': SECRET}]}}, **where)


class Base(Scratch):
    def setUp(self):
        super().setUp()
        self.t3 = self.home/'.t3/userdata'
        self.cache = self.cc/'cache'
        (self.cache/'limits').mkdir(parents=True)
        (self.t3/'logs/provider').mkdir(parents=True)
        put(self.cc/'accounts', f'personal {self.cc} a@example.invalid *\n'
            f'work {self.home}/.claude-work b@example.invalid\n')
        put(self.cc/'account-limits', 'work * 5h 90 80\n')
        put(self.t3/'settings.json', {'providerInstances': {
            'claudeAgent': {'driver': 'claudeAgent'},
            'claudeAgent_work': {'driver': 'claudeAgent',
                                 'config': {'homePath': f'{self.home}/.claude-work'}}}})
        (self.bin/'cc-account').symlink_to(REPO/'bin/cc-account')
        put(self.bin/'wz', '#!/bin/sh\necho "$@" >>"$HOME/toasts"\n', 0o755)

    def log(self, *lines, name='events.thread-a.log'):
        with (self.t3/'logs/provider'/name).open('a') as f:
            f.write(''.join(lines))

    def read(self):
        subprocess.run(['bash', '-c', 'source "$HOME/.claude/bin/cc-account" --lib; '
                        'acct_t3_limits now'], env=self.env, check=True)

    def row(self, name='-work'):
        p = self.cache/f'rate-limits{name}'
        return p.read_text().rstrip('\n').split('\t') if p.exists() else None

    def set(self, *row, name='-work'):
        put(self.cache/f'rate-limits{name}', '\t'.join(map(str, row)) + '\n')


class Logs(Base):
    def test_each_account_its_own(self):
        self.log(limits(NOW - 9, 0.29, 0.05), limits(NOW - 8, 0.87, 0.35, thread='b',
                                                     instance='claudeAgent'))
        self.read()
        self.assertEqual(self.row(), [str(NOW - 9), '29', str(R5), '5', str(R7), '-'])
        self.assertEqual(self.row(''), [str(NOW - 8), '87', str(R5), '35', str(R7), '-'])
        self.assertEqual({p.name for p in self.cache.glob('rate-limits*')},
                         {'rate-limits', 'rate-limits-work'})

    def test_an_older_reading_never_wins(self):
        self.set(NOW - 5, 31, R5, 6, R7, '{"x":1}')
        self.log(limits(NOW - 9, 0.29, 0.05))
        self.read()
        self.assertEqual(self.row()[:2], [str(NOW - 5), '31'])

    def test_a_newer_one_wins_even_when_lower(self):
        self.set(NOW - 50, 60, R5, 99, R7, '{"x":1}')
        self.log(limits(NOW - 9, 0.02, 0.05))
        self.read()
        self.assertEqual(self.row(), [str(NOW - 9), '2', str(R5), '5', str(R7), '{"x":1}'])

    def test_newest_of_two_sessions_whatever_the_order(self):
        self.log(limits(NOW - 5, 0.4, 0.1), name='events.thread-a.log')
        self.log(limits(NOW - 9, 0.3, 0.1, thread='b'), name='events.thread-b.log')
        self.read()
        self.assertEqual(self.row()[1], '40')

    def test_a_reply_renews_only_what_it_agrees_with(self):
        self.log(limits(NOW - 900, 0.29, 0.05), reply(NOW - 20))
        self.read()
        self.assertEqual(self.row()[:2], [str(NOW - 20), '29'])
        self.set(NOW - 15, 33, R5, 5, R7, '-')
        self.log(reply(NOW - 3))
        self.read()
        self.assertEqual(self.row()[:2], [str(NOW - 15), '33'])

    def test_an_error_message_or_a_past_window_renews_nothing(self):
        self.log(limits(NOW - 900, 0.29, 0.05), reply(NOW - 20, model='<synthetic>'))
        self.log(limits(NOW - 900, 0.5, 0.2, r5=NOW - 100, instance='claudeAgent', thread='c'),
                 reply(NOW - 20, instance='claudeAgent', thread='c'))
        self.read()
        self.assertEqual(self.row()[0], str(NOW - 900))
        self.assertEqual(self.row('')[0], str(NOW - 900))

    def test_a_refusal_fills_its_window_and_keeps_the_other(self):
        self.set(NOW - 50, 97, R5, 40, R7, '-')
        self.log(line(NOW - 9, {'type': 'rate_limit_event', 'rate_limit_info': {
            'status': 'rejected', 'rateLimitType': 'five_hour', 'resetsAt': R5}}))
        self.read()
        self.assertEqual(self.row(), [str(NOW - 9), '100', str(R5), '40', str(R7), '-'])

    def test_goes_on_where_it_stopped_half_lines_and_rotation(self):
        whole = limits(NOW - 9, 0.30, 0.05)
        self.log(limits(NOW - 30, 0.29, 0.05), whole[:200])
        self.read()
        self.assertEqual(self.row()[1], '29')
        self.log(whole[200:])
        old = self.t3/'logs/provider/events.thread-a.log'
        old.rename(f'{old}.1')
        self.log(reply(NOW - 8))
        self.read()
        self.assertEqual(self.row()[:2], [str(NOW - 8), '30'])

    def test_what_is_not_an_event_of_claude(self):
        fake = json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {
            'unifiedWindows': {'five_hour': {'utilization': 1, 'resetsAt': R5}}}})
        asked = {'type': 'assistant', 'message': {'model': 'm', 'content': [
            {'type': 'tool_use', 'input': {'payload': json.loads(fake)}}]}}
        self.log('garbage\n', line(NOW - 5, {'type': 'user', 'text': fake}), line(NOW - 5, asked),
                 limits(NOW - 5, 'x', None), limits(NOW - 5, 0.9, 0.9, instance='stranger'),
                 limits(NOW - 4, 0.9, 0.9).replace('incoming', 'outgoing'))
        self.read()
        self.assertIsNone(self.row())

    def test_keeps_no_text_and_no_work_when_quiet(self):
        self.log(limits(NOW - 9, 0.29, 0.05), reply(NOW - 8))
        self.read()
        for p in self.cache.rglob('*'):
            if p.is_file():
                self.assertNotIn(SECRET, p.read_text())
        before = (self.cache/'t3-limits').stat().st_ino
        self.read()
        self.assertEqual((self.cache/'t3-limits').stat().st_ino, before)

    def test_no_t3_at_all(self):
        shutil.rmtree(self.home/'.t3')
        self.read()
        self.assertIsNone(self.row())


class Hook(Base):
    def hook(self, kind, entry='t3-code'):
        r = subprocess.run([REPO/'hooks/cc-limits.sh', kind], input='{}', text=True,
                           capture_output=True, env=dict(
                               self.env, CLAUDE_CODE_ENTRYPOINT=entry,
                               CLAUDE_CONFIG_DIR=f'{self.home}/.claude-work'))
        self.assertEqual((r.returncode, r.stderr), (0, ''))
        time.sleep(0.1)
        return r.stdout

    def toasts(self):
        p = self.home/'toasts'
        return p.read_text().splitlines() if p.exists() else []

    def later(self, seconds):
        """The mark as if it had been made this much earlier"""
        p = self.cache/'limits/blind-work'
        first, last, *rest = p.read_text().split()
        put(p, ' '.join([str(int(first) - seconds), str(int(last) - seconds), *rest]) + '\n')

    def account(self):
        return subprocess.run([REPO/'bin/cc-account', 'limits', self.home], env=self.env,
                              text=True, capture_output=True).stdout

    def board(self, size='20x100'):
        for name in ('cc-board', 'cc-colour'):
            if not (self.bin/name).exists():
                (self.bin/name).symlink_to(REPO/'bin'/name)
        put(self.home/'panes', [dict(pane_id=5, workspace='main', tab_id=1, window_id=1, title='zsh',
            cwd=self.home.as_uri() + '/', size=dict(rows=40, cols=160))])
        put(self.bin/'wzcli', '#!/bin/bash\n[[ $1 != list ]] || cat "$HOME/panes"\n', 0o755)
        put(self.cc/'wezterm-sessions/5', self.sid + '\n')
        put(self.bin/'cc-fleet', '#!/bin/bash\ncat "$HOME/roster"\n', 0o755)
        put(self.home/'roster', '\t'.join(
            ['main', '1', '1', '5', 'a', 'idle', '', '60', '1', 'p', 'Row', self.sid]) + '\n')
        out = subprocess.run([self.bin/'cc-board', '--once', '--all'], text=True,
                             env=dict(self.env, CC_BOARD_SIZE=size), capture_output=True,
                             stdin=subprocess.DEVNULL).stdout
        self.assertIn('Row', out)
        self.assertLessEqual(len(out.rstrip('\n').split('\n')), int(size.split('x')[0]))
        return out

    def test_the_cap_stops_a_t3_agent_on_a_fresh_figure(self):
        self.set(NOW - 4000, 10, R5, 5, R7, '-')
        self.log(limits(NOW - 5, 0.95, 0.05))
        self.assertIn('95% of its 5h limit', self.hook('tool'))
        self.assertIn('"decision":"block"', self.hook('prompt'))

    def test_a_terminal_session_does_not_read_the_logs(self):
        self.log(limits(NOW - 5, 0.95, 0.05))
        self.assertEqual(self.hook('tool', 'cli'), '')
        self.assertIsNone(self.row())

    def test_blind_warns_once_and_stops_nothing(self):
        self.set(NOW - 4000, 10, R5, 5, R7, '-')
        self.assertEqual(self.hook('prompt'), '')
        self.assertFalse((self.cache/'limits/blind-work').exists())
        self.assertEqual(self.hook('tool'), '')
        self.assertEqual(self.toasts(), [])
        self.assertNotIn('not known', self.board() + self.account())
        self.later(70)
        for _ in range(3):
            self.assertEqual(self.hook('tool'), '')
        self.assertEqual(len(self.toasts()), 1)
        hm = time.strftime('%H:%M', time.localtime(NOW - 4000))
        self.assertIn(f'work limits not known since {hm}', self.board())
        self.assertIn(f'not known since {hm}', self.account())
        self.assertNotIn('personal limits', self.board())
        self.assertIn('work limits not known', self.board('12x44'))

        self.log(limits(NOW - 5, 0.11, 0.05))
        self.assertNotIn('not known', self.account() + self.board())
        self.hook('tool')
        self.assertFalse((self.cache/'limits/blind-work').exists())
        self.assertEqual(len(self.toasts()), 1)

    def test_one_stale_look_long_ago_is_not_blind(self):
        self.set(NOW - 4000, 10, R5, 5, R7, '-')
        self.hook('tool')
        self.later(3000)
        self.hook('tool')
        self.assertEqual(self.toasts(), [])

    def test_never_a_figure(self):
        self.hook('tool')
        self.later(70)
        self.hook('tool')
        self.assertEqual(len(self.toasts()), 1)
        self.assertIn('work limits not known', self.board())
        self.assertIn('not known: no figure', self.account())

    def test_the_old_cap_still_holds_when_blind(self):
        self.set(NOW - 4000, 95, R5, 5, R7, '-')
        self.assertIn('95% of its 5h limit', self.hook('tool'))


class Live(unittest.TestCase):
    def test_a_turn_in_t3_reaches_the_file(self):
        from t3_server import Server, wait_until
        s = Server()
        self.addCleanup(s.close)
        cc = s.home/'.claude'
        (cc/'bin').mkdir()
        (cc/'bin/cc-account').symlink_to(REPO/'bin/cc-account')
        (s.home/'fake-limits').write_text(json.dumps({
            'status': 'allowed', 'rateLimitType': 'five_hour', 'resetsAt': R5, 'unifiedWindows': {
                'five_hour': {'utilization': 0.42, 'resetsAt': R5},
                'seven_day': {'utilization': 0.07, 'resetsAt': R7}}}))
        s.start('hello', 'limits')
        file = cc/'cache/rate-limits'

        def there():
            subprocess.run(['bash', '-c', 'source "$HOME/.claude/bin/cc-account" --lib; '
                            'acct_t3_limits now'], check=True)
            return file.exists()
        self.assertTrue(wait_until(there, 20, 0.3))
        at, *rest = file.read_text().rstrip('\n').split('\t')
        self.assertEqual(rest, ['42', str(R5), '7', str(R7), '-'])
        self.assertLess(abs(time.time() - int(at)), 30)


if __name__ == '__main__':
    if len(sys.argv) < 2 or 'Live' in sys.argv[1]:
        from t3_server import enter
        enter()
    unittest.main()
