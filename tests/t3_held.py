"""A queue T3 holds, after a stop or a restart, and what wz send does to it. On an isolated T3.
python3 -B tests/t3_held.py"""
import subprocess
import sys
import time
import unittest

from t3_server import REPO, Case, enter, wait_until

SEND = """import sys
sys.path.insert(0, sys.argv[1])
import t3_link
print(t3_link.deliver(sys.argv[2], '', sys.argv[3]))"""


class Held(Case):
    def held(self, name, *typed, restart=False):
        """A thread with nothing running, one message of an agent's held, and these of Jacob's"""
        t = self.server.start('hello', name)
        self.assertTrue(wait_until(lambda: t.runs and not t.active(), 30))
        self.say(t, f'hold {name}-go')
        self.assertTrue(wait_until(t.active, 15))
        self.assertIn('queued as its next turn', self.send(t, '[from ann] one'))
        for text in typed:
            self.say(t, text)
        self.assertTrue(wait_until(lambda: len(t.queued()) == 1 + len(typed), 10))
        if restart:
            self.server.down()
            self.server.up()
            self.server.client.link_up.wait(20)
        else:
            self.server.client.command('run.interrupt', threadId=t.id, runId=t.active()['id'],
                                       reason='test', holdQueue=True)
        self.assertTrue(wait_until(lambda: not t.active() and len(t.queued()) == 1 + len(typed) and
                                   all(r.get('queueHeld') for r in t.queued()), 40), t.runs)
        return t

    def say(self, t, text):
        """As the window does"""
        self.server.client.command(
            'message.dispatch', threadId=t.id, messageId=f'm{time.monotonic_ns()}', text=text,
            attachments=[], createdBy='user', creationSource='web',
            dispatchMode={'type': 'queue_after_active'})

    def send(self, t, text):
        r = subprocess.run([sys.executable, '-B', '-c', SEND, REPO/'fleet', t.id, text],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def order(self, t):
        """What it was asked, in turn, after the one that held it up. T3 itself goes on with a turn
        its restart cut short"""
        runs = sorted((r for r in t.runs.values() if r.get('startedAt')), key=lambda r: r['startedAt'])
        said = [t.messages[r['userMessageId']]['text'] for r in runs][2:]
        return [x for x in said if not x.startswith('Continue where you left off.')]

    def goes_on(self, t, first):
        """That one, then all that were held, in their order"""
        self.assertTrue(wait_until(lambda: len(self.order(t)) == 3 and not t.active(), 30), t.runs)
        self.assertEqual(self.order(t), [first, '[from ann] one', 'typed'])

    def test_an_agents_starts_and_lets_all_go(self):
        t = self.held('Alpha', 'typed')
        self.assertIn('given to T3 as a turn · the 2 held in its queue go on after it',
                      self.send(t, '[from bob] two'))
        self.goes_on(t, '[from bob] two')

    def test_after_a_restart_of_t3(self):
        t = self.held('Beta', 'typed', restart=True)
        self.assertIn('the 2 held', self.send(t, '[from bob] two'))
        self.goes_on(t, '[from bob] two')

    def test_never_joins_one_that_is_held(self):
        t = self.held('Gamma')
        self.assertIn('the 1 held', self.send(t, '[from ann] two'))
        self.assertTrue(wait_until(lambda: len(self.order(t)) == 2 and not t.active(), 30), t.runs)
        self.assertEqual(self.order(t), ['[from ann] two', '[from ann] one'])

    def test_one_of_the_window_does_the_same(self):
        t = self.held('Delta', 'typed')
        self.say(t, 'last')
        self.goes_on(t, 'last')


if __name__ == '__main__':
    enter()
    unittest.main()
