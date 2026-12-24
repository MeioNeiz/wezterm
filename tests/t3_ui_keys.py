"""Random keys in the T3 UI, against a real T3 server and a fake claude: is each message
there once (read, queued or in the box), and in the order typed?
python3 -B tests/t3_ui_keys.py [Keys|Starts] [SEED,SEED...], about 10s a seed of Keys and 25s
of Starts. The seeds below each found a fault once; a failure prints the seed that repeats it.
Starts also fails, by order only, where other work fills the machine: not settled yet"""
import json
import random
import signal
import sys
import time
import unittest

from t3_server import Case, enter, wait_until

SEEDS = {'Keys': [62, 66, 73, 204], 'Starts': [1, 5]}
KEYS = {'enter': '\r', 'tab': '\t', 'esc': '\x1b', 'up': '\x1b[A', 'now': '\x18\x13'}


def rest(u, seconds):
    """What a person does between two keys. pump() alone waits for a quiet screen"""
    end = time.monotonic() + seconds
    while True:
        u.pump(0)
        if time.monotonic() >= end:
            return
        time.sleep(.01)


def text_of(t, run):
    return (t.messages.get(run['userMessageId']) or {}).get('text') or ''


class Trial(Case):
    def begin(self, title):
        t = self.server.start('hello', title)
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 15))
        u = self.ui(t.id)
        u.until('Echo: hello')
        return t, u

    def story(self, t):
        rows = [f'run {r["ordinal"]} {text_of(t, r)!r} {r["status"]}' + ' held' * bool(
            r.get('queueHeld')) for r in sorted(t.runs.values(), key=lambda r: r['ordinal'])]
        return '\n'.join(rows + [f'given {i["text"]!r} {i["status"]} {i.get("inputIntent")}'
                                 for i in sorted(t.turnItems.values(), key=lambda i: i['ordinal'])
                                 if i['type'] == 'user_message'])


class Keys(Trial):
    STEPS = 14

    def play(self, seed):
        """What was typed, as (key, message), and the box as the last window left it"""
        rnd = random.Random(seed)
        t, u = self.begin(f'Keys {seed}')
        did = []
        for step in range(self.STEPS):
            what = rnd.choices([*KEYS, 'kill'], [10, 3, 1, 1, 2, .4])[0] if step else 'enter'
            if what == 'kill':
                rest(u, .2)  # a key it never read is not one it lost
                u.close(signal.SIGKILL)
                u = self.ui(t.id)
                u.until(lambda s: '● working' in s or '● idle' in s)
                did.append((what, ''))
                continue
            mark = f'm{seed}x{step:02}' if what in ('enter', 'tab', 'now') else ''
            long = mark and (not step or rnd.random() < .25)
            u.send((rnd.choice(['slower ', 'on ']) if long else '') + mark + KEYS[what])
            rest(u, rnd.choice([0, 0, .03, .1, .3, 1]))
            if what == 'up':
                for _ in range(15):  # nothing was queued: one sent before would go again
                    rest(u, .1)
                    if 'earlier message' in u.screen.text():
                        while 'earlier message' in u.screen.text():
                            u.send('\x1b[B')
                            rest(u, .1)
                        break
            if what == 'esc':
                rest(u, .3)  # with a letter close behind it is alt
            did.append((what, mark))
        self.quiet(t, u)
        u.send('\x04')
        rest(u, .5)
        u.close(signal.SIGTERM)
        return t, did

    @staticmethod
    def quiet(t, u):
        last, end = None, time.monotonic() + 12
        while time.monotonic() < end:
            rest(u, 2)
            now = [(r['id'], r['status']) for r in t.runs.values()], len(t.turnItems)
            if now == last:
                return
            last = now

    def box(self, t, seed):
        """What the window has on disk for the box, for Up, and on its way"""
        rows = [json.loads(p.read_text()) for p in self.server.home.rglob('*.json')
                if f'm{seed}x' in p.read_text() and 'draft' in p.read_text()[:400]]
        # As settle() has it: one on its way that T3 knows is not put back
        here = {r['userMessageId'] for r in t.runs.values()} | set(t.messages)
        gone = lambda q: t.runs.get(q['run'], {}).get('status', 'cancelled') == 'cancelled'
        return json.dumps([[k.get('draft'), k.get('stash'), k.get('cleared'),
                            [m['text'] for m in k.get('sending') or [] if m['mid'] not in here],
                            [q['text'] for q in k.get('taking') or [] if gone(q)]]
                           for k in rows if isinstance(k, dict)])

    def test(self):
        for seed in SEEDS['Keys']:
            with self.subTest(seed=seed):
                t, did = self.play(seed)
                # T3 puts what an earlier turn never got in front of a message, as history
                read = [x.split('\nUser message:\n')[-1] for x in self.server.read(t.sid())]
                box = self.box(t, seed)
                running = t.active() or {}
                queued = [text_of(t, r) for r in t.queued()] + [
                    i['text'] for i in t.turnItems.values()  # given to the turn, not read yet
                    if i['type'] == 'user_message' and i['status'] == 'pending' and
                    i.get('runId') == running.get('id')]
                wrong = []
                for _, mark in did:
                    at = [sum(mark in x for x in read), sum(mark in x for x in queued),
                          box.count(mark)]
                    if mark and sum(at) != 1:
                        wrong.append(f'{mark}: read {at[0]}, queued {at[1]}, in the box {at[2]}')
                for (key, a), (then, b) in zip(did, did[1:]):
                    if key == then == 'enter':
                        at = [[n for n, x in enumerate(read) if x.endswith(m)] for m in (a, b)]
                        # One that came as its turn ended T3 queues again, behind the others
                        late = sum(text_of(t, r).endswith(a) for r in t.runs.values()) > 1
                        if all(at) and at[0][0] > at[1][0] and not late:
                            wrong.append(f'{b} before {a}')
                self.assertFalse(wrong, f'\n{did}\nread {read}\nqueued {queued}\nbox {box}\n' +
                                 self.story(t))


class Starts(Trial):
    def test(self):
        """Five at once while a turn starts. An even seed takes a new thread for each round, an
        odd one stops the turn and goes on in the same one"""
        for seed in SEEDS['Starts']:
            rnd, u = random.Random(seed), None
            for n in range(8):
                if not u or seed % 2 == 0:
                    if u:
                        u.close(signal.SIGTERM)
                    t, u = self.begin(f'Starts {seed} {n}')
                u.send(f'slower {n}\r')
                said = [f's{seed}r{n}m{i}' for i in range(5)]
                for text in said:
                    rest(u, rnd.choice([0, .03, .06, .1, .2, .3]))
                    u.send(text + '\r')
                got = lambda: [p for p in self.server.prompts(t.sid()) if p in said]
                wait_until(lambda: u.pump(.02) or len(got()) >= 5, 5)
                with self.subTest(seed=seed, round=n):
                    self.assertEqual(got(), said, '\n' + self.story(t))
                rest(u, .1)
                u.send('\x1b')
                self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active(), 8))
                rest(u, .3)
                if '❯ Message' not in u.screen.text():  # twice in an empty box leaves
                    u.send('\x03')
                    rest(u, .3)


if __name__ == '__main__':
    enter()
    if len(sys.argv) > 1 and sys.argv[-1].replace(',', '').isdigit():
        seeds = [int(n) for n in sys.argv.pop().split(',')]
        SEEDS = {name: seeds for name in SEEDS}
    unittest.main(verbosity=0)
