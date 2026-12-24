"""Images through the T3 UI in a terminal, an isolated T3 server and a fake claude or the real
Codex with a fake model: python3 -B tests/t3_pictures_live.py [Claude|Codex], about 30s each"""
import json
import os
import re
import signal
import time
import unittest

from t3_pictures import PNG, fake
from t3_server import Case, Server, enter, wait_until


class WithCodex(Server):
    codex = True


def settled(t):
    return wait_until(lambda: t.runs and not t.active() and not t.queued(), 15)


def attached(t):
    return [[(a['name'], a['sizeBytes']) for a in i['attachments']] for i in t.items()
            if i['type'] == 'user_message' and i.get('attachments')]


class Claude(Case):
    def windows(self, *rows, **kw):
        """In the server's own HOME, which the UI under test has too"""
        home = self.server.home
        fake(home, *rows, **kw)
        (home/'.claude/bin').mkdir(exist_ok=True)
        (home/'wezterm').replace(home/'.claude/bin/wezterm')

    def test_clipboard_and_file_to_the_agent(self):
        self.windows(('image', PNG))
        t = self.server.start('hello', 'Pictures')
        assert settled(t)
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('compare \x16')
        u.until('❯ compare [Image 1]')
        u.until('clipboard-')
        (self.server.repo/'my plan.png').write_bytes(PNG + b'2')
        u.send(f' with \x1b[200~"{self.server.repo}/my plan.png" \x1b[201~')
        u.until('compare [Image 1] with [Image 2]')
        u.send('x\x7f\x7f')
        u.until(lambda s: 'compare [Image 1] with' in s and '[Image 2]' not in s)
        u.send(f'\x1b[200~{self.server.repo}/my\\ plan.png\x1b[201~\r')
        u.until('Image 2: my plan.png')
        self.assertTrue(wait_until(lambda: settled(t) and attached(t)))
        (one, two), = attached(t)
        self.assertRegex(one[0], r'^clipboard-\d{6}\.png$')
        self.assertEqual((one[1], two), (len(PNG), ('my plan.png', len(PNG) + 1)))
        said, = [p for p in self.server.prompts() if p.startswith('compare')]
        self.assertTrue(said.startswith('compare [Image 1] with [Image 2]'))
        self.assertIn('[Attached image "my plan.png" is saved at: ', said)

    def test_queued_taken_back_after_a_kill_and_sent(self):
        self.windows(('image', PNG))
        t = self.server.start('slower', 'Queue')
        u = self.ui(t.id)
        u.until(lambda s: 'part ' in s)
        u.send('look \x16')
        u.until('clipboard-')
        kept = self.server.home/'.cache/cc-t3-ui'
        self.assertTrue(wait_until(lambda: any(
            'look ' in p.read_text() for p in kept.glob('*.json')), 5))
        u.close(signal.SIGKILL)
        u = self.ui(t.id)
        u.until(lambda s: '❯ look [Image 1]' in s and 'Working' in s)
        u.send('\t')
        u.until(lambda s: '❯ look [Image 1]' in s and '⎿  Queued' in s and '❯ Press up' in s)
        (self.server.repo/'plan.png').write_bytes(PNG + b'2')
        u.send(f'and \x1b[200~{self.server.repo}/plan.png\x1b[201~\t')
        u.until(lambda s: '❯ and [Image 1]' in s and '❯ Press up' in s)
        u.send('\x1b[A')
        u.until(lambda s: '❯ look [Image 1]' in s and '  and [Image 2]' in s and '⎿' not in s)
        self.assertTrue(wait_until(lambda: not t.queued()))
        u.send(' now\t')
        u.until(lambda s: '  and [Image 2] now' in s and '⎿  Queued' in s)
        u.send('\x1b')
        u.until('Queue held')
        u.send('\x1bq')
        u.until('Echo: look [Image 1]')
        self.assertTrue(settled(t))
        self.assertIn('look [Image 1]\nand [Image 2] now', self.server.prompts(t.sid())[-1])
        (one, two), = attached(t)
        self.assertEqual((one[1], two), (len(PNG), ('plan.png', len(PNG) + 1)))

    def test_killed_while_they_come_back(self):
        """Each is once in the queue or in the box, and has its image there"""
        t = self.server.start('slower', 'Killed with images')
        self.assertTrue(wait_until(t.active, 15))
        u = self.ui(t.id)
        u.until('part ')
        kept = self.server.home/'.cache/cc-t3-ui'

        def asked():
            """What comes back is on disk, and T3 was only just told"""
            return any('"taking": [{' in p.read_text() for p in kept.glob('*.json'))
        # None: at that moment, with T3 not able to answer
        for n, wait in enumerate((0, .03, None, None, .3)):
            said = [f'one{n}', f'two{n}']
            for size, name in enumerate(said, len(PNG)):
                path = self.server.repo/f'{name}.png'
                path.write_bytes(PNG.ljust(size, b'x'))
                u.send(f'{name} \x1b[200~{path}\x1b[201~\t')
            self.assertTrue(wait_until(lambda: len(t.queued()) == 2), u.screen.text())
            u.until(lambda s: f'❯ two{n} [Image 1]' in s)
            u.send('\x1b[A')
            if wait is None:
                end = time.monotonic() + 5
                while not asked() and time.monotonic() < end:
                    pass
                os.killpg(self.server.process.pid, signal.SIGSTOP)
                try:
                    u.close(signal.SIGKILL)
                    self.assertTrue(asked())
                finally:
                    os.killpg(self.server.process.pid, signal.SIGCONT)
            else:
                time.sleep(wait)
                u.close(signal.SIGKILL)
            u = self.ui(t.id)
            u.until(lambda s: '● working' in s and 'part ' in s)
            u.pump(.5)
            queued = [t.messages[r['userMessageId']]['text'] for r in t.queued()]
            box = re.split(r'─{9,}', u.screen.text())[-2]
            self.assertEqual([' '.join(queued).count(name) + box.count(name) for name in said],
                             [1, 1], (wait, queued, u.screen.text()))
            if len(queued) < 2:
                u.send('\t')
                self.assertTrue(wait_until(lambda: len(t.queued()) == len(queued) + 1),
                                u.screen.text())
            self.assertEqual(sorted(
                (a['name'], a['sizeBytes']) for r in t.queued()
                for a in t.messages[r['userMessageId']]['attachments']),
                [(f'{name}.png', size) for size, name in enumerate(said, len(PNG))])
            for run in t.queued():
                self.server.client.command('queued-run.cancel', threadId=t.id, runId=run['id'])
            self.assertTrue(wait_until(lambda: not t.queued()), wait)
            u.until('❯ Message')

    def test_enter_then_away_and_back_before_it_is_read(self):
        self.windows(('image', PNG), wait='go')
        t, other = self.server.start('hello', 'Alpha'), self.server.start('hi there', 'Bravo')
        assert settled(t) and settled(other)
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('precious \x16')
        u.until('precious [Image 1]')
        u.send('\r')
        u.until('❯ Message')
        u.send('\x10')
        u.until('Bravo')
        u.send('Bravo')
        u.pump(.3)
        u.send('\r')
        u.until('Echo: hi there')
        u.send('\x07')
        u.until('Echo: hello')
        u.pump(1)
        self.assertNotIn('never accepted', u.screen.text())
        u.until('❯ Message')
        (self.server.home/'go').touch()
        u.until('Echo: precious [Image 1]')
        self.assertTrue(settled(t))
        self.assertEqual(len(attached(t)), 1)
        self.assertRegex(u.screen.text(), r'❯ Message')

    def test_nothing_on_the_clipboard(self):
        self.windows(('text', b''))
        t = self.server.start('hello', 'Nothing')
        assert settled(t)
        u = self.ui(t.id, size=(30, 100))
        u.until('Echo: hello')
        u.send('mine \x16')
        u.until(lambda s: 'no image on the clipboard, only text' in s and '[Image' not in s)
        self.assertIn('❯ mine', u.screen.text())


class Codex(Case):
    @classmethod
    def setUpClass(cls):
        cls.server = WithCodex()
        cls.addClassCleanup(cls.server.close)

    def test_the_picture_reaches_its_model(self):
        t = self.server.start('hello', 'Codex pictures', codex=True)
        assert settled(t)
        u = self.ui(t.id)
        u.until('Echo: hello')
        (self.server.repo/'plan.png').write_bytes(PNG)
        u.send(f'see \x1b[200~{self.server.repo}/plan.png\x1b[201~')
        u.until('see [Image 1]')
        u.send('\r')
        u.until('Echo: see [Image 1]', 20)
        asked = [json.loads(x) for x in
                 (self.server.home/'fake-openai.log').read_text().splitlines()]
        self.assertTrue(any(r.get('user', '').startswith('see') and r.get('images')
                            for r in asked), asked)


if __name__ == '__main__':
    enter()
    unittest.main()
