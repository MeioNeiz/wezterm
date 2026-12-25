"""The T3 UI in a pseudo-terminal against a real, isolated T3 server and a fake claude.
python3 -B tests/t3_ui.py [Class], about 20s a class; classes can run at once"""
import base64
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from t3_server import REPO, Case, Server, enter, new_id, wait_until
from t3_client import GONE_IN, T3Error, message  # noqa: E402

TEXTS = ('user_message', 'assistant_message')


def texts(t):
    return [i['text'] for i in t.items() if i['type'] in TEXTS]


def settled(t):
    return wait_until(lambda: t.runs and not t.active() and not t.queued(), 15)


class Reading(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.long = cls.server.start('long', 'Long one')
        cls.tool = cls.server.start('tool', 'Tool one')
        # Their own threads: a draft outlives its test
        cls.sizes = cls.server.start('long', 'Sizes')
        cls.draft = cls.server.start('tool', 'Draft')
        assert all(map(settled, (cls.long, cls.tool, cls.sizes, cls.draft)))

    def test_choose_a_thread_and_come_back(self):
        u = self.ui('--pick')
        u.until(lambda s: 'Long one' in s and 'Tool one' in s)
        u.send('tool')
        u.until(lambda s: 'Long one' not in s)
        u.send('\r')
        u.until('Listed the files.')
        u.send('\x10')
        u.until('type to filter')
        u.send('\x1b')
        u.until(lambda s: 'type to filter' not in s and 'Listed the files.' in s)
        u.send('\x04')
        self.assertEqual(u.screen.unknown, [])
        self.assertEqual(u.close(), 0)
        self.assertEqual(u.screen.modes & {'?1049', '?2004', '?1002', '?1006'}, set())

    def test_a_thread_that_is_not_there(self):
        """T3 answers the subscription with a failure, not a snapshot"""
        from t3_view import Thread
        t = self.server.threads['gone'] = Thread('gone')
        self.server.client.subscribe('gone', 'orchestration.subscribeThread', {'threadId': 'gone'})
        self.assertTrue(wait_until(lambda: t.ended))
        self.server.client.unsubscribe('gone')

    def test_switching_mixes_nothing(self):
        u = self.ui('long-one')
        u.until('Line 199')
        for want, other, seen in (('tool', 'Line 1', 'Listed the files.'),
                                  ('long', 'Listed', 'Line 199')) * 3:
            u.send('\x10' + want + ' one\r')
            u.until(lambda s: seen in s and '❯ Message' in s)
            self.assertNotIn(other, u.screen.text())

    def test_previous_thread_restores_draft_and_scroll(self):
        u = self.ui('long-one', size=(30, 130))
        u.until('Line 199')
        u.send('\x1b[H')
        u.until('❯ long')
        u.send('remember me')
        u.until('❯ remember me')
        u.send('\x10tool one\r')
        u.until('Listed the files.')
        u.send('\x07')
        u.until(lambda s: '❯ remember me' in s and '❯ long' in s and 'Line 199' not in s)
        u.send('\x03\x04')
        self.assertEqual(u.close(), 0)
        self.ui().until('Line 199')

    def test_open_by_title_or_say_why_not(self):
        self.ui('tool-one').until('Listed the files.')
        self.ui('nothing').until('no T3 thread "nothing"')

    def test_scrolling_keeps_its_place(self):
        u = self.ui('long-one', size=(20, 80))
        u.until('Line 199')
        u.send('\x1b[5~\x1b[5~')
        u.until('scrolled back')
        first = u.screen.text().splitlines()[1]
        u.send('typing does not move it')
        u.until('typing does not')
        self.assertEqual(u.screen.text().splitlines()[1], first)
        u.send('\x15\x1b[H')
        u.until('❯ long')
        u.send('\x1b[F')
        u.until('Line 199')
        u.send('\x1b[<64;1;1M')
        u.until('scrolled back')
        u.send('\x1b[<65;1;1M' * 3)
        u.until(lambda s: 'scrolled back' not in s)

    def test_find_in_the_talk_and_his_own_message(self):
        u = self.ui('long-one', size=(20, 80))
        u.until('Line 199')
        end = u.screen.text().splitlines()[1:14]
        u.send('a draft\x1b[1;3A')
        u.until(lambda s: s.splitlines()[1].startswith('❯ long'))
        u.send('/')
        u.until('Find')
        u.send('line 7')
        u.until('of 11')
        u.send('8\r')
        u.until(lambda s: 'Line 78' in s and '1 of 1' in s and 'a draft' in s)
        u.send('/')
        u.until('Find')
        u.send('Line 12\x1b[A')
        u.until(lambda s: 'of 11' in s and 'Line 12' in s)
        u.send('\x03')  # back to where that one began
        u.until(lambda s: 'Line 78' in s and 'a draft' in s and 'Find' not in s)
        time.sleep(.5)
        u.send('no')
        u.until('a draftno')
        u.send('\x15\x1b[F')
        u.until('Line 199')
        self.assertEqual(u.screen.text().splitlines()[1:14], end)
        u.send('/find zebra\r')
        u.until('nothing found')
        u.send('\x1b')
        u.until(lambda s: 'Find' not in s and 'Line 199' in s)
        u.send('\x04')  # leaves no draft for the next test
        u.close()

    def test_a_larger_window_and_back_keeps_the_place(self):
        u = self.ui('long-one', size=(20, 80))
        u.until('Line 199')
        u.send('\x1b[<64;1;1M' * 3)
        u.until('scrolled back')
        first = u.screen.text().splitlines()[1]
        for size in ((50, 80), (20, 80), (44, 140), (20, 80)):
            u.resize(*size)
            u.until('Line 199' if size[0] > 20 else 'scrolled back')
            u.pump(.2)
        self.assertEqual(u.screen.text().splitlines()[1], first)

    def test_a_question_mark_and_a_click_in_the_box(self):
        u = self.ui('draft', size=(30, 60))
        u.until('❯ Message')
        u.send('?')
        u.until('any key goes back')
        u.send('\x1b')
        u.until('❯ Message')
        u.send('日本語 ' * 12 + 'end')
        u.until('語 end')
        rows = u.screen.text().splitlines()
        y = max(i for i, row in enumerate(rows) if row.startswith('❯')) + 1
        self.assertTrue(rows[y].startswith('  日本語'), rows[y])
        # The second half of the second character
        u.send(f'\x1b[<0;6;{y + 1}M\x1b[<0;6;{y + 1}m')
        u.pump(.2)
        self.assertEqual((u.screen.y, u.screen.x), (y, 4))
        u.send('?')
        u.until('日?本語')
        self.assertEqual(u.screen.unknown, [])

    def test_every_size_and_the_draft_survives(self):
        u = self.ui('sizes')
        u.until('Line 199')
        u.send('\x1b[200~a draft 日本語\nof two lines\x1b[201~')
        u.until('of two lines')
        for size in ((40, 140), (12, 40), (6, 24), (3, 10), (1, 5), (30, 90)):
            u.resize(*size)
            # Wait for this terminal size to draw before applying the next.
            # Under CPU pressure 150ms can elapse before SIGWINCH is handled.
            u.until(lambda frame: bool(frame.strip()), 3)
            u.pump(.1)
        text = u.until('Line 199')
        self.assertIn('a draft 日本語\n  of two lines', text)
        self.assertEqual(u.screen.unknown, [])
        self.assertEqual((u.screen.y, u.screen.x), (27, 14))

    def test_tool_output_is_fetched_when_asked_for(self):
        u = self.ui('tool-one')
        u.until('● Bash')
        self.assertNotIn('README.md', u.screen.text())
        u.send('\x0f')
        u.until('README.md')

    def test_the_draft_outlives_the_ui(self):
        for end in ('\x04', signal.SIGTERM, signal.SIGKILL):
            u = self.ui('draft')
            u.until('Listed the files.')
            if end == '\x04':
                u.send('keep me\x1b\r')
                u.until('keep me')
                u.close(signal.SIGHUP)
                continue
            u.until('keep me')
            u.send('+')
            import hashlib
            plus = '++' if end == signal.SIGKILL else '+'
            u.until('  ' + plus)
            key = f'{self.server.base}\0{self.draft.id}'.encode()
            path = (self.server.home/'.cache/cc-t3-ui' /
                    (hashlib.sha256(key).hexdigest()[:32] + '.json'))
            self.assertTrue(wait_until(lambda: path.exists() and
                            json.loads(path.read_text())['draft'] == 'keep me\n' + plus))
            u.close(end)
        u = self.ui('draft')
        u.until('  ++')
        second = self.ui('draft')
        second.until('open in another window')
        second.close(signal.SIGTERM)
        u.send('\x03')
        u.until(lambda s: 'keep me' not in s)
        u.send('\x19')
        u.until('keep me')
        u.send('\x03\x04')
        u.close()

    def test_the_session_is_revoked(self):
        import subprocess

        def mine():
            out = subprocess.run(['t3', 'auth', 'session', 'list', '--json'], capture_output=True,
                                 text=True).stdout
            return out.count('"cc-t3-ui"')
        before = mine()
        u = self.ui('tool-one')
        u.until('Listed')
        self.assertEqual(mine(), before + 1)
        u.send('\x04')
        self.assertEqual(u.close(), 0)
        self.assertEqual(mine(), before)


class Ids(Case):
    MODES = {'?1049', '?2004', '?1002', '?1006', '?2026'}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.one, cls.two = (cls.server.start('hello', 'Same name') for _ in range(2))
        cls.live = cls.server.start('hello', 'Live')
        assert all(map(settled, (cls.one, cls.two, cls.live)))

    def test_the_header_and_two_of_one_name(self):
        self.ui('same-name').until('names 2 threads')
        for t in (self.one, self.two):
            u = self.ui('t3:' + t.id[-6:], size=(30, 120))
            text = u.until('Echo: hello')
            self.assertRegex(text.splitlines()[0], '^ @same-name +repo ')
            for w in (80, 60, 40):
                u.resize(30, w)
                text = u.until(lambda s: 'Echo: hello' in s and '● idle' in s)
                self.assertIn('@same-name', text.splitlines()[0])
                self.assertNotIn(t.id[-6:], text)
            u.send('/id\r')
            self.assertIn(t.id, u.until('No terminal detected').replace('\n', ''))
            self.assertEqual(u.screen.unknown, [])

    def test_the_panel_has_both_ids_whole(self):
        u = self.ui(self.one.id, size=(30, 60))
        u.until('Echo: hello')
        u.send('/id\r')
        text = u.until('No terminal detected')
        self.assertIn(self.one.id, text.replace('\n', ''))
        self.assertIn(self.one.sid(), text.splitlines())
        self.assertIn(str(self.server.repo), text.replace('\n', ''))
        self.assertLessEqual({'?1002', '?1006'}, u.screen.modes)

    def test_a_drag_copies_the_text(self):
        import base64
        said = 'a line of words that is longer than the window is wide'
        t = self.server.start(said, 'Dragged')
        assert settled(t)
        u = self.ui(t.id, size=(30, 40))
        rows = u.until('window is wide').splitlines()
        seen, feed = [], u.screen.feed
        u.screen.feed = lambda text: (seen.append(text), feed(text))
        y = next(i for i, r in enumerate(rows) if 'Echo:' in r)
        last = next(i for i, r in enumerate(rows) if i > y and 'wide  ' in r)  # its time is not copied
        u.send(f'\x1b[<0;1;{y + 1}M\x1b[<32;20;{y + 1}M\x1b[<32;40;{last + 1}M')
        u.pump(.3)
        self.assertNotIn(']52;', ''.join(seen), 'copied before the release')
        u.send(f'\x1b[<0;40;{last + 1}m')
        u.until(f'copied {len(said) + 6} characters')
        got = re.findall(r'\x1b\]52;c;(\S+?)\x1b\\', ''.join(seen))
        self.assertEqual([base64.b64decode(g).decode() for g in got], ['Echo: ' + said])
        self.assertEqual(u.screen.unknown, [])

    def test_one_click_copies(self):
        import base64
        u = self.ui(self.one.id, size=(30, 100))
        u.until('Echo: hello')
        seen, feed = [], u.screen.feed
        u.screen.feed = lambda text: (seen.append(text), feed(text))
        u.send('a draft')
        top = u.until('❯ a draft').splitlines()[0]
        for text, value, note in (('@same', 'same-name', 'copied name'),):
            seen.clear()
            u.send(f'\x1b[<0;{top.index(text) + 1};1M\x1b[<0;{top.index(text) + 1};1m')
            u.until(note)
            got = re.search(r'\x1b\]52;c;(\S+?)\x1b\\', ''.join(seen))[1]
            self.assertEqual(base64.b64decode(got).decode(), value)
        u.until(lambda s: 'copied' not in s, 5)
        seen.clear()
        u.send('\x1b[<0;1;1M\x1b[<0;5;5M')
        u.pump(.3)
        self.assertNotIn(']52;', ''.join(seen))
        self.assertIn('❯ a draft', u.screen.text())
        self.assertEqual(u.screen.unknown, [])
        # A draft outlives its test
        u.send('\x03\x04')
        self.assertEqual(u.close(), 0)

    def test_freeze_through_a_stream(self):
        u = self.ui(self.live.id)
        u.until('Echo: hello')
        u.send('slow\r')
        u.until('part 1.')
        u.send('my draft')
        u.until('❯ my draft')
        for key in ('\x1b', '\x1bc'):
            u.send('\x1bc')
            still = u.until('Frozen')
            self.assertFalse(u.screen.modes & {'?1002', '?1006'})
            u.pump(.4)
            time.sleep(.4)
            u.pump()
            self.assertEqual(u.screen.text(), still)
            u.send(key)
            u.until(lambda s: 'Frozen' not in s and '❯ my draft' in s and s != still)
            self.assertLessEqual({'?1002', '?1006'}, u.screen.modes)
        u.until('part 9.')
        u.send('\x03')
        u.until('❯ Message')
        u.send('\x1b')
        u.until('Stopped')

    def test_leaving_while_frozen_restores_the_terminal(self):
        for how in ('/id\r', '\x1bc'):
            for end in (signal.SIGTERM, signal.SIGHUP, None):
                u = self.ui(self.one.id)
                u.until('Echo: hello')
                u.send(how)
                u.until('Frozen' if how == '\x1bc' else 'Agent details')
                if end is None:
                    u.send('\x1b')
                    # A frozen screen shows the box as well
                    u.until(lambda s: '❯ Message' in s and 'Frozen' not in s)
                    u.send('\x04')
                self.assertEqual(u.close(end), 0)
                self.assertFalse(u.screen.modes & self.MODES)
                self.assertIn('?25', u.screen.modes)


class Mail(Case):
    """To this machine's inboxes and to a Mac that only ever sent a list"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import agent_mail
        from agent_mail_fixture import A, machine
        machine(cls.server.home)
        os.environ.update(CC_MAIL_HOME=f'{cls.server.home}/mail', CC_MAIL_HOST='pc')
        cls.addClassCleanup(lambda: [os.environ.pop(k) for k in ('CC_MAIL_HOME', 'CC_MAIL_HOST')])
        cls.mail, cls.A = agent_mail, A
        agent_mail.save_peer('mac', [
            dict(kind='claude', id=A, name='alpha', state='blocked', where='sims'),
            dict(kind='t3', id='thread:x:77aa01', name='Rings', state='asking', where='sims')])

    def open(self, title):
        t = self.server.start('hello', title)
        assert settled(t)
        u = self.ui(t.id, size=(30, 100))
        u.until('Echo: hello')
        return t, u

    def test_left_here_and_read(self):
        t, u = self.open('Near')
        u.send('@alpha')
        text = u.until('alpha@mac')
        self.assertNotIn('blocked', text)
        self.assertIn(f'claude:{self.A[-6:]}', text)
        u.send('\r')
        u.until('inbox, does not wake')
        u.send('look at this\r')
        u.until("left in alpha's inbox · unread")
        m, = [m for m in self.mail.messages() if m['from']['id'] == t.id]
        self.assertEqual((m['to']['host'], m['to']['id']), ('pc', self.A))
        self.mail.receipt(m, 'read', by=self.A)
        u.until('To alpha · read', 20)
        self.assertFalse((self.server.home/'touched').exists())

    def test_waits_for_the_mac_then_is_read(self):
        t, u = self.open('Far')
        for want, to, on in (('alpha@mac', self.A, 'inbox, does not wake'),
                             ('rings@mac', 'thread:x:77aa01', 'T3 queued turn')):
            u.send('@' + want)
            u.until('Inbox only' if want[0] == 'a' else 'T3 turn')
            u.send('\r')
            u.until(lambda s: on in s and 'on mac' in s)
            u.send(f'for {want}\r')
            u.until(f'To {want} · waiting for mac')
            m, = [m for m in self.mail.messages() if m['text'] == f'for {want}']
            self.assertEqual((m['to']['host'], m['to']['id']), ('mac', to))
        u.send('\x0e')
        text = u.until('To rings@mac  t3:77aa01  waiting for mac')
        self.assertNotIn('retry', text)
        u.send('r')
        u.pump(.3)
        u.send('\x1b')
        self.mail.receipt(m, 'arrived')
        u.until('To rings@mac · on mac, not given to T3', 20)

    def test_an_unknown_machine_is_refused_and_kept_in_the_box(self):
        t, u = self.open('Nowhere')
        u.send('/mail alpha@moon hi\r')
        u.until('no relay to moon')
        self.assertIn('❯ /mail alpha@moon hi', u.screen.text())


class Starting(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.from_ = cls.server.start('hello', 'From here')
        assert settled(cls.from_)

    def made(self, title):
        """The threads of one title that T3 itself lists"""
        from t3_view import Shell
        shell, c = Shell(), self.server.client
        old, c.on_event = c.on_event, lambda n, v: (
            shell.apply(v) if n == 'again' else old(n, v))
        try:
            c.subscribe('again', 'orchestration.subscribeShell', {})
            assert wait_until(lambda: shell.loaded and shell.threads)
        finally:
            c.unsubscribe('again')
            c.on_event = old
        return [t for t in shell.threads.values() if t['title'] == title]

    def test_new_from_ctrl_p_with_the_first_message_at_once(self):
        u = self.ui(self.from_.id, size=(30, 110))
        u.until('Echo: hello')
        u.send('\x10')
        u.until('+ New thread')
        u.send('\x1b[A\r')
        self.assertNotIn('full-access', u.until('Opus 5.6 · medium'))
        # All in one write: nothing waits for T3
        u.send('Quick one,\x1b[200~and\n\n  this\x1b[201~\r')
        u.send('second words\r')
        u.send('and a draft')
        u.until(lambda s: 'Echo: second words' in s and '❯ and a draft' in s, 20)
        row, = self.made('Quick one,and')
        self.assertIn('@quick-one,and ', u.screen.text())
        t = self.server.watch(row['id'])
        said = 'Quick one,and\n\n  this'
        self.assertEqual(texts(t), [said, 'Echo: ' + said, 'second words', 'Echo: second words'])
        self.assertEqual(t.thread['runtimeMode'], 'full-access')
        self.assertEqual(u.screen.unknown, [])

    def test_an_empty_one(self):
        u = self.ui(self.from_.id, size=(30, 110))
        u.until('Echo: hello')
        u.send('/new\r')
        u.until('First message, or enter')
        u.send('\r')
        u.until(lambda s: '@new-thread-' in s and 'No messages yet' in s, 20)

    def typed(self, *args, folder=None):
        return self.ui(size=(30, 110), command=[
            'bash', '-c', 'cd "$1" && shift && exec bash "$@"', 'x',
            str(folder or self.server.repo), str(REPO/'bin/cc-t3-ui'), '--new', *args])

    def looked_at(self):
        # A plain cc-t3-ui opens on this one
        u = self.ui(self.from_.id)
        u.until('Echo: hello')
        u.close(signal.SIGTERM)
        u = self.ui()
        u.until('Echo: hello')
        u.close(signal.SIGTERM)

    def test_a_typed_claude(self):
        self.looked_at()
        u = self.typed('claude')
        u.send('typed early ')
        self.assertIn('New thread', u.until('Opus 5.6'))
        u.send('and late\r')
        u.until('Echo: typed early and late', 20)
        self.assertNotIn('Echo: hello', u.screen.text())

    def test_a_typed_one_does_not_show_the_last_thread(self):
        self.looked_at()
        u = self.typed('claude')
        u.until('Opus 5.6')
        # T3's list comes after the box
        with self.assertRaises(AssertionError):
            u.until('Echo: hello', 4)
        self.assertIn('New thread', u.screen.text())
        u.send('\x1b')
        u.until('+ New thread')
        self.assertNotIn('Echo: hello', u.screen.text())

    def test_a_typed_claude_with_its_prompt_in_a_folder_of_the_project(self):
        below = self.server.repo/'below'
        below.mkdir()
        self.looked_at()
        u = self.typed('claude', '--effort', 'high', '--', 'straight away', folder=below)
        u.until('Echo: straight away', 20)
        row, = self.made('straight away')
        self.assertEqual(row['worktreePath'], str(below))
        self.assertEqual(row['modelSelection']['options'], [{'id': 'effort', 'value': 'high'}])

    def test_up_in_a_new_one_brings_the_prompts_of_the_folder(self):
        place = self.server.repo/'earlier'
        place.mkdir()
        file = self.server.home/'.claude/history.jsonl'
        old = file.read_text() if file.exists() else None
        self.addCleanup(lambda: file.unlink() if old is None else file.write_text(old))
        file.write_text((old or '') + json.dumps(dict(
            display='from native', project=str(place), timestamp=1000, pastedContents={})) + '\n')
        u = self.typed('claude', '--', 'from t3', folder=place)
        u.until('Echo: from t3', 20)
        u.close(signal.SIGTERM)
        u = self.typed('claude', folder=place)
        u.until('Opus 5.6')
        u.send('draft')
        u.until('draft')
        u.send('\x1b[A')
        u.until(lambda s: 'from t3' in s and 'draft' not in s)
        u.send('\x1b[A')
        u.until('from native')
        u.send('\r')
        u.until('Echo: from native', 20)
        self.assertEqual(len(self.made('from native')), 1)

    def test_the_lists_in_the_box_of_a_typed_claude(self):
        # T3 keeps a folder's list for minutes, so one no other test has asked about
        place = self.server.repo/'with skills'
        skill = place/'.claude/skills/deploy/SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('---\nname: deploy\ndescription: Ship it\n---\nx')
        (place/'gear.zig').write_text('')
        u = self.typed('claude', folder=place)
        u.until('Opus 5.6')
        u.send('/')
        u.until(' ❯ /project')
        u.send('dep')
        u.until(' ❯ /deploy  Ship it')
        u.send('\r')
        u.until('❯ /deploy')
        u.send('with @gea')
        u.until(' ❯ gear.zig')
        u.send('\t')
        u.until('❯ /deploy with @gear.zig')
        self.assertIn('New thread', u.screen.text())
        u.send('\r')
        u.until('Echo: /deploy with @gear.zig', 20)
        self.assertEqual(u.screen.unknown, [])

    def test_words_for_a_new_thread_outlive_the_window(self):
        import signal
        cache = self.server.home/'.cache/cc-t3-ui'
        for i, end in enumerate(('ctrl-d', signal.SIGHUP, signal.SIGKILL)):
            with self.subTest(end):
                u = self.typed('claude')
                u.until('Opus 5.6')
                u.send(f'thought {i}')
                u.until(f'❯ thought {i}')
                if end == 'ctrl-d':
                    u.send('\x1b')
                    u.until('/new brings back')
                    u.send('\x04')
                    u.close()
                else:
                    self.assertTrue(wait_until(lambda: any(
                        f'thought {i}' in p.read_text() for p in cache.glob('words-*.json'))))
                    u.close(end)
                u = self.typed('claude')
                u.until('up brings it back')
                u.send('\x1b[A')
                u.until(f'❯ thought {i}')
                u.send('\r')
                u.until(f'Echo: thought {i}', 20)
                u.close(signal.SIGTERM)

    def test_a_typed_claude_in_a_folder_of_no_project(self):
        place = self.server.home/'letters'
        place.mkdir()
        u = self.typed('claude', folder=place)
        self.assertIn('letters', u.until('Opus 5.6', 20))
        u.send('dear all\r')
        u.until('Echo: dear all', 20)
        row, = self.made('dear all')
        self.assertEqual(row['worktreePath'], str(place))

    def test_what_t3_cannot_take_is_left_to_a_native_one(self):
        for args, why in (
                (('codex',), 'Codex provider'),
                (('claude', '--model', 'nope'), 'does not offer the model nope'),
                (('claude', '--account', 'nobody'), 'no account nobody')):
            with self.subTest(args):
                u = self.typed(*args)
                self.assertIn(why, u.until('native, not T3', 20))
                self.assertEqual(u.close(), 3)

    def test_changing_the_open_thread(self):
        t = self.server.start('hello', 'Changing')
        assert settled(t)
        u = self.ui(t.id, size=(30, 110))
        u.until('Echo: hello')
        u.send('/effort high\r')
        u.until('Now Opus 5.6 high')
        u.send('/model sonnet 5.6\r')
        u.until('Now Sonnet 5.6 high')
        u.send('\x1b[Z')
        u.until('plan  ● idle')
        u.send('/mode\r')
        u.until('Permission mode')
        u.send('approval\r')
        u.until('approval-required · plan')
        self.assertTrue(wait_until(lambda: t.thread['runtimeMode'] == 'approval-required'))
        self.assertEqual(t.thread['modelSelection'], {
            'instanceId': 'claudeAgent', 'model': 'claude-sonnet-5-6',
            'options': [{'id': 'effort', 'value': 'high'}]})
        self.assertEqual(t.thread['interactionMode'], 'plan')
        u.send('again\r')
        # A mode change restarts the fake without its history, so T3 tells it that first
        self.assertTrue(wait_until(lambda: len(t.runs) == 2 and not t.active(), 20))
        self.assertTrue(texts(t)[-1].endswith('again'))

    def test_effort_and_model_by_their_keys(self):
        t = self.server.start('hello', 'Keys')
        assert settled(t)
        u = self.ui(t.id, size=(40, 110))
        u.until('Echo: hello')

        def now(model, effort):
            self.assertTrue(wait_until(lambda: t.thread['modelSelection'] == {
                'instanceId': 'claudeAgent', 'model': model,
                'options': [{'id': 'effort', 'value': effort}]}), t.thread['modelSelection'])
        u.send('/effort medium\r')
        u.until('Now Opus 5.6 medium')
        u.send('a draft\x1b[1;2A')
        u.until('Now Opus 5.6 high')
        # Faster than T3 answers, and with the message right behind them
        u.send('\x1b[1;2A\x1b[1;2A\x1b[1;2A\x1b[1;2B\r')
        u.until('Echo: a draft')
        now('claude-opus-5-6', 'xhigh')
        self.assertEqual(t.runs and max(t.runs.values(), key=lambda r: r['ordinal'])[
            'modelSelection']['options'][0]['value'], 'xhigh')
        u.send('slow\r')
        u.until('part 1.')
        u.send('\x1b[1;2B')
        u.until('Opus 5.6 high')
        u.send('\x1b')
        u.until('Stopped')
        now('claude-opus-5-6', 'high')
        u.send('kept\x1bp')
        u.until('type to filter')
        u.send('sonnet 5.6\r')
        u.until('Now Sonnet 5.6 high')
        u.until('❯ kept')
        now('claude-sonnet-5-6', 'high')

    def test_a_mode_chosen_during_a_turn(self):
        t = self.server.start('hello', 'Midway')
        assert settled(t)
        u = self.ui(t.id, size=(30, 110))
        u.until('Echo: hello')
        u.send('slow\r')
        u.until('part 1.')
        u.send('/mode approval-required\r')
        u.until('approval-required after this turn')
        self.assertEqual(t.thread['runtimeMode'], 'full-access')
        u.send('\x1b')
        u.until('Stopped')
        u.until('Now Opus 5.6 · approval-required')
        self.assertEqual(t.thread['runtimeMode'], 'approval-required')

    def test_usage_during_a_turn_sends_nothing(self):
        now = int(time.time())
        cache = self.server.home/'.claude/cache'
        cache.mkdir(exist_ok=True)
        (cache/'rate-limits').write_text(f'{now}\t14\t{now + 8000}\t50\t{now + 90000}\t-\n')
        t = self.server.start('hello', 'Limits')
        assert settled(t)
        u = self.ui(t.id, size=(40, 110))
        u.until('Echo: hello')
        u.send('slow\r')
        u.until('part 1.')
        u.send('/usage\r')
        u.until(lambda s: 'esc closes' in s and '14%' in s and '50%' in s)
        self.assertTrue(t.active())
        u.send('\x1b')
        u.until(lambda s: 'esc closes' not in s)
        self.assertTrue(t.active(), 'the esc was its own')
        self.assertFalse(t.queued())
        self.assertNotIn('/usage', ' '.join(texts(t) + self.server.prompts(t.sid())))
        u.send('\x1b')
        u.until('Stopped')

    def test_killed_while_t3_is_down_makes_one(self):
        u = self.ui(self.from_.id, size=(30, 110))
        u.until('Echo: hello')
        u.send('/new Survivor\r')
        u.until('Opus 5.6 · medium')
        os.killpg(self.server.process.pid, signal.SIGSTOP)
        try:
            u.send('\rwords kept\r')
            u.until('Sent as soon as')
            u.send('tail')
            u.until('❯ tail')
            # Drafts are written twice a second
            time.sleep(.8)
            u.close(signal.SIGKILL)
        finally:
            os.killpg(self.server.process.pid, signal.SIGCONT)
        u = self.ui(size=(30, 110))
        text = u.until(lambda s: '@survivor ' in s and '❯ Survivor' in s and '● idle' in s, 20)
        self.assertRegex(text, r'❯ Survivor\s+words kept\s+tail')
        u.pump(.5)
        row, = self.made('Survivor')
        self.assertEqual(self.server.watch(row['id']).runs, {})


class Under(Case):
    """Subagents, both kinds"""

    def go(self, name):
        (self.server.home/name).touch()

    def test_claudes_own_is_read_while_it_works(self):
        t = self.server.start('agent mill', 'Parent')
        u = self.ui(t.id, size=(30, 100))
        shown = u.until('◌ mill: Reading mill.md')
        self.assertRegex(shown, r'◌ Agent mill  Reading mill\.md')
        box = shown.splitlines().index(next(r for r in shown.splitlines() if r.startswith('❯ Mess')))
        u.send('a thought')
        u.until('❯ a thought')
        y, row = next((y, r) for y, r in enumerate(u.screen.text().splitlines(), 1)
                      if '◌ Agent mill' in r)
        x = row.index('mill') + 1
        u.send(f'\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m')
        shown = u.until(lambda s: 'I am at mill.' in s and 'subagent of @parent' in s)
        self.assertIn('● working', shown)
        u.send('do more\r')
        u.until('Only to read: @parent gives it its work')
        self.go('mill')
        u.until('● idle')
        self.assertEqual(self.server.prompts(t.sid()), ['agent mill'])
        u.send('\x07')
        shown = u.until(lambda s: '● Agent mill  mill is done' in s and '❯ a thought' in s)
        self.assertNotIn('◌', shown)
        self.assertTrue(shown.splitlines()[box].startswith('❯ a thought'))
        # What was typed in it is still there
        u.send('\x10')
        u.until('└ mill')
        u.send('mill\r')  # by name: whichever thread ran last is on top
        u.until(lambda s: '❯ do more' in s and 'I am at mill.' in s)
        self.assertEqual(u.screen.unknown, [])

    def test_what_one_of_t3s_asks_is_answered_in_it(self):
        t = self.server.start('delegate approve', 'Boss', mode='approval-required')
        u = self.ui(t.id, size=(30, 100))
        shown = u.until(lambda s: '? Approve asks for permission · click it, or ctrl-p' in s and
                        '? Agent Approve  asks for permission' in s)
        self.assertIn('● asking', shown)
        self.assertNotIn('Do you want', shown)
        # Its clock runs though the parent has no turn
        u.until(lambda s: re.search(r'Agent Approve  asks for permission [3-9]s', s))
        u.send('1')
        u.until('❯ 1')
        u.send('\x7f\x10')
        u.until(lambda s: re.search(r'\? Boss .*asking', s) and re.search(r'\? └ Approve .*asking', s))
        u.send('approve\r')
        u.until(lambda s: 'touch danger' in s and 'Do you want to allow it?' in s and
                '❯ 1. Allow once' in s)
        u.send('1')
        u.until(lambda s: 'Permission: ' in s and '"behavior"' in s and '● idle' in s)
        u.send('\x07')
        shown = u.until(lambda s: '● Agent Approve  Permission: ' in s)
        self.assertNotIn('asks', shown)
        self.assertEqual(u.screen.unknown, [])

    def test_a_question_goes_to_its_parent_and_he_may_answer_it(self):
        t = self.server.start('delegate ask', 'Chief')
        u = self.ui(t.id, size=(30, 100))
        shown = u.until(lambda s: '◌ Ask: asks its parent' in s and 'Delegated.' in s)
        self.assertNotIn('● asking', shown)
        u.send('\x10ask\r')
        # Its parent agent is the one asked, so he has to say that he answers
        u.until(lambda s: 'Which colour?' in s and 'tab to answer' in s)
        u.send('\t')
        u.until('❯ 1. Red')
        u.send('2')
        u.until(lambda s: 'You said ' in s and 'Blue' in s)
        self.assertEqual(u.screen.unknown, [])


    def test_esc_twice_stops_one_and_its_parent_is_told(self):
        t = self.server.start('delegate slower one', 'Foreman')
        u = self.ui(t.id, size=(30, 100))
        u.until('◌ Slower One')
        u.send('\x10slower one\r')
        u.until(lambda s: 'part 1.' in s and 'esc twice stops it' in s)
        u.send('\x1b')
        u.until('esc again stops this subagent · @foreman goes on')
        time.sleep(.8)
        u.send('\x1b')
        u.until('Stopped · @foreman is told')
        self.assertTrue(wait_until(lambda: '[interrupted]' in self.server.prompts(t.sid())[-1]))
        self.assertEqual(u.screen.unknown, [])


class Bang(Case):
    """! first in the box, through a real terminal and T3"""

    def test_run_shown_sent_and_drawn_again(self):
        t = self.server.start('hello', 'Shelled')
        u = self.ui(t.id, size=(30, 100))
        u.until('Echo: hello')
        (self.server.repo/'some file').touch()
        u.send('!')
        u.until('! enter runs it in')
        u.send('ls; pwd; exit 3\r')
        u.until(lambda s: '⎿  some file' in s and str(self.server.repo) in s and
                'exit 3 · goes with your next message' in s)
        self.assertEqual(len(t.runs), 1)
        # Another window, and this one again: it is on disk
        u.send('\x04')
        self.assertEqual(u.close(), 0)
        u = self.ui(t.id, size=(30, 100))
        u.until('exit 3 · goes with your next message')
        u.send('what is that?\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == 2 and not t.active(), 15))
        u.until(lambda s: '❯ what is that?' in s and 'goes with' not in s and '● idle' in s)
        self.assertEqual(self.server.prompts(t.sid())[-1], (
            '<bash-input>ls; pwd; exit 3</bash-input>\n<bash-stdout>some file\n'
            f'{self.server.repo}</bash-stdout>\n<bash-exit-code>3</bash-exit-code>\n\n'
            'what is that?'))
        # The fake says the tags again, the message itself has none
        shown = u.until('! ls; pwd; exit 3\n  ⎿  some file')
        shown = shown.rstrip().rsplit('\n', 1)[0]  # but the line below the box, which has how it starts
        self.assertEqual(shown.count('<bash-input>'), shown.count('● Echo: <bash-input>'))
        u.send('\x1b[A')
        u.until('❯ what is that?')
        u.send('\x1b[A')
        u.until('❯ !ls; pwd; exit 3')
        self.assertEqual(u.screen.unknown, [])

    def test_what_was_left_with_an_ampersand_outlives_a_restart(self):
        t = self.server.start('hello', 'Outlives')
        u = self.ui(t.id, size=(30, 100))
        u.until('Echo: hello')
        beat = self.server.repo/'beat'
        self.addCleanup(beat.unlink, missing_ok=True)
        u.send('!(for i in $(seq 200); do echo $i; echo $i >beat; sleep .1; done) & echo begun\r')
        u.until(lambda s: '⎿' in s and 'begun' in s and 'goes with your next message' in s, 15)
        u.send('kept over it')
        u.until('❯ kept over it')
        u.send('\x15/restart\r')
        u.pump(4)
        u.until(lambda s: 'Echo: hello' in s and 'goes with your next message' in s, 15)
        first = int(beat.read_text() or 0)
        self.assertTrue(wait_until(lambda: u.pump(.02) or int(beat.read_text() or 0) > first + 5, 5))
        u.send('more\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == 2 and not t.active(), 15))
        self.assertTrue(self.server.prompts(t.sid())[-1].endswith('</bash-exit-code>\n\nmore'))
        self.assertEqual(u.screen.unknown, [])

    def test_typed_all_through_a_restart(self):
        t = self.server.start('hello', 'Typed on')
        u = self.ui(t.id, size=(30, 100))
        u.until('Echo: hello')
        u.send('/restart\r')
        words = 'every one of these words is typed while a new window comes up in the old place'
        for c in words:
            u.send(c)
            u.pump(.05)
        u.send('\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == 2 and not t.active(), 15))
        self.assertEqual(self.server.prompts(t.sid())[-1], words)
        u.until('● Echo: every one')
        self.assertEqual(u.screen.unknown, [])

    def ahead(self, t, typed, **kw):
        """A window with keys already waiting when it takes the terminal"""
        u = self.ui(size=(30, 100), command=[
            'bash', '-c', 'echo ready; read -rsd %; exec bash "$@"', 'x',
            str(REPO/'bin/cc-t3-ui'), t.id], **kw)
        u.until('ready')
        u.send('%' + typed)
        return u

    def test_typed_before_the_window_has_the_terminal(self):
        t = self.server.start('hello', 'Ahead')
        u = self.ahead(t, 'the first words\rand\x1b[A \x1b[200~a\npaste\x1b[201~\x1b\x04\x1b')
        u.until('Echo: hello')
        u.until(lambda s: '❯ the first words' in s and '  and a' in s and '  paste' in s)
        u.pump(1)
        self.assertEqual(len(t.runs), 1)
        time.sleep(.7)  # sooner it is refused once
        u.send('!\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == 2 and not t.active(), 15))
        self.assertEqual(self.server.prompts(t.sid())[-1], 'the first words\nand a\npaste!')

    def test_keys_from_before_the_window_stop_nothing(self):
        t = self.server.start('slow', 'Runs on')
        self.assertTrue(wait_until(t.active))
        u = self.ahead(t, '\x1b\x1b')
        u.until('part 2.')
        time.sleep(1)
        u.pump()
        self.assertTrue(t.active())

    def test_typed_before_the_thread_is_found(self):
        t = self.server.start('hello', 'Early')
        u = self.ui(t.id, size=(30, 100))
        u.until(lambda s: 'connecting' in s or 'Looking for' in s)
        u.send('early words\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == 2 and not t.active(), 15))
        self.assertEqual(self.server.prompts(t.sid())[-1], 'early words')
        self.assertEqual(u.screen.unknown, [])

    def test_beside_a_turn_and_through_esc_and_a_closed_window(self):
        t = self.server.start('hello', 'Beside')
        self.addCleanup((self.server.repo/'pid').unlink, missing_ok=True)
        u = self.ui(t.id, size=(30, 100))
        u.until('Echo: hello')
        u.send('slow\r')
        u.until('part 2.')
        u.send('!echo $$ > pid; echo here; sleep 600\r')
        u.until(lambda s: '⎿  here' in s and 'esc stops it' in s)
        u.send('typed meanwhile')
        u.until('❯ typed meanwhile')
        u.send('\x1b')
        u.until('stopped by the user after')
        self.assertTrue(t.active(), 'the turn goes on')
        pid = int((self.server.repo/'pid').read_text())
        self.assertFalse(os.path.exists(f'/proc/{pid}'))
        self.assertIn('❯ typed meanwhile', u.screen.text())
        u.send('\x15!echo $$ > pid; echo again; sleep 600\r')
        u.until('⎿  again')
        u.close(signal.SIGHUP)
        pid = int((self.server.repo/'pid').read_text())
        self.assertTrue(wait_until(lambda: not os.path.exists(f'/proc/{pid}'), 3))
        u = self.ui(t.id, size=(30, 100))
        u.until(lambda s: 'stopped as the window closed' in s and '⎿  again' in s)
        self.assertEqual(u.screen.unknown, [])

    def test_as_much_as_goes_along_arrives(self):
        t = self.server.start('hello', 'Much')
        u = self.ui(t.id, size=(50, 100))
        u.until('Echo: hello')
        for n in range(3):
            u.send(f'!seq {n} 100000\r')
            u.until(lambda s: s.count('goes with your next message') == n + 1)
        u.send('add it up\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == 2 and not t.active(), 15))
        got = self.server.prompts(t.sid())[-1]
        self.assertGreater(len(got), 59_000)
        self.assertEqual(got.count('99999\n100000</bash-stdout>'), 3)
        self.assertTrue(got.endswith('\n\nadd it up'))

    def test_in_a_worktree(self):
        folder = self.server.root/'apart'
        subprocess.run(['git', '-C', self.server.repo, 'worktree', 'add', '-q', '--detach', folder],
                       check=True)
        got = self.server.client.call('orchestration.launchThread', {
            'commandId': new_id(), 'projectId': self.server.project, 'title': 'Apart',
            'creationSource': 'web', 'runtimeMode': 'full-access', 'interactionMode': 'default',
            'modelSelection': {'instanceId': 'claudeAgent', 'model': 'claude-opus-5-6'},
            'workspaceStrategy': {'type': 'existing_worktree', 'worktreePath': str(folder)},
            'initialMessage': {'messageId': new_id(), 'text': 'hello', 'attachments': []}})
        t = self.server.watch(got['threadId'])
        self.assertTrue(settled(t))
        u = self.ui(t.id, size=(30, 150))
        u.until('Echo: hello')
        u.send('!touch made; pwd\r')
        u.until('goes with your next message')
        self.assertTrue((folder/'made').exists())
        self.assertFalse((self.server.repo/'made').exists())


class Archived(Case):
    def archive(self, text, title):
        t = self.server.start(text, title)
        self.assertTrue(settled(t))
        self.server.client.command('thread.archive', threadId=t.id)
        self.assertTrue(wait_until(lambda: t.thread.get('archivedAt')))
        return t

    def test_found_by_name_read_and_gone_on_with(self):
        here, t = self.server.start('hello', 'Here'), self.archive('mend the fence', 'Pond')
        first, was = t.sid(), t.thread['archivedAt']
        u = self.ui(here.id, size=(30, 110))
        u.until('Echo: hello')
        u.send('\x10pond')
        u.until(lambda s: '▫ Pond' in s and 'archived' in s)
        u.send('\r')
        u.until(lambda s: 'Echo: mend the fence' in s and '● archived' in s)
        u.send('go on\r')
        u.until('Enter again to unarchive and send')
        self.assertEqual((len(t.runs), t.thread['archivedAt']), (1, was))
        time.sleep(.7)  # sooner, it is taken for a key held down
        u.send('\r')
        u.until(lambda s: 'Echo: go on' in s and '● archived' not in s, 20)
        self.assertTrue(wait_until(lambda: len(t.runs) == 2 and settled(t)))
        self.assertEqual((t.sid(), t.thread['archivedAt']), (first, None))
        self.assertEqual(u.screen.unknown, [])

    def test_its_name_is_taken_by_now(self):
        old = self.archive('hello', 'Mill')
        new = self.server.start('hello', 'mill')
        self.assertTrue(settled(new))
        u = self.ui(old.id, size=(30, 110))
        u.until('● archived')
        u.send('go on\r')
        u.until('Enter again to unarchive and send · another agent is @mill now')
        time.sleep(.7)
        u.send('\r')
        u.until('Echo: go on', 20)
        self.assertEqual([t.thread['title'] for t in (old, new)], ['Mill', 'mill'])

    def test_found_by_what_was_said(self):
        here = self.server.start('sell the cart', 'Stall')
        other, old = self.server.start('buy a zebra', 'Market'), self.archive('lose a zebra', 'Fair')
        self.assertTrue(settled(here) and settled(other))
        u = self.ui(here.id, size=(30, 110))
        u.until('Echo: sell the cart')
        u.send('\x10zebra')
        # T3 does not look in archived ones
        self.assertNotIn('Fair', u.until(lambda s: '“ Market  ❯ buy a zebra' in s))
        u.send('\r')
        u.until('Echo: buy a zebra')
        # By its id, as a handover names it
        u = self.ui(old.id, size=(30, 110))
        u.until(lambda s: 'Echo: lose a zebra' in s and '● archived' in s)

    def test_out_of_the_archive_nothing_starts_by_itself(self):
        t, c = self.server.start('wait', 'Shelf'), self.server.client
        self.assertTrue(wait_until(lambda: (t.active() or {}).get('status') == 'running'))
        u = self.ui(t.id, size=(30, 110))
        u.until('Message, read in this turn')
        u.send('queued one\t')
        self.assertTrue(wait_until(t.queued))
        u.send('\x1b')
        u.until('Queue held')
        c.command('thread.archive', threadId=t.id)
        u.until('● archived')
        c.command('thread.unarchive', threadId=t.id)
        self.assertTrue(wait_until(lambda: not t.thread['archivedAt']))
        time.sleep(1)
        # T3 has cancelled what was queued when it was archived
        self.assertEqual([r['status'] for r in t.ordered()], ['interrupted', 'cancelled'])


class TwoAccounts(Server):
    """A T3 with a second Claude login, and cc-account's own files to say whose it is"""

    def up(self):
        claude = self.home/'.claude'
        (claude/'bin').mkdir(exist_ok=True)
        for name in ('cc-account', 'cc-colour'):
            (claude/'bin'/name).symlink_to(REPO/'bin'/name)
        (claude/'accounts').write_text('personal ~/.claude a@example.invalid *\n'
                                       f'work ~/.claude-work b@example.invalid {self.repo}\n')
        (self.home/'.claude-work').mkdir()
        (self.base/'userdata').mkdir()
        (self.base/'userdata/settings.json').write_text(json.dumps({'providerInstances': {
            'claudeAgent_work': {'driver': 'claudeAgent', 'displayName': 'Claude work',
                                 'config': {'homePath': str(self.home/'.claude-work')}}}}))
        super().up()


class Accounts(Case):
    @classmethod
    def setUpClass(cls):
        cls.server = TwoAccounts()
        cls.addClassCleanup(cls.server.close)
        cls.from_ = cls.server.start('hello', 'On personal')
        assert settled(cls.from_)

    def test_the_name_is_in_its_sessions_colour(self):
        import subprocess
        u = self.ui(self.from_.id, size=(30, 120))
        seen, feed = [], u.screen.feed
        u.screen.feed = lambda text: (seen.append(text), feed(text))

        def hue():
            return subprocess.run(['bash', REPO/'bin/cc-colour', '--ansi', self.from_.sid()],
                                  capture_output=True, text=True, check=True).stdout.strip()

        def drawn(want):
            return wait_until(lambda: u.pump(.1) or
                              re.search(re.escape(want) + r'(\x1b\[\d+m)*@on-personal', ''.join(seen)), 5)
        first = hue()
        self.assertTrue(drawn(first), seen[-3:])
        other = next(n for n in ('pink', 'blue') if n != subprocess.run(
            ['bash', REPO/'bin/cc-colour', '--name', self.from_.sid()], capture_output=True,
            text=True).stdout.strip())
        (self.server.home/'.claude/session-colours').write_text(f'{self.from_.sid()}\t{other}\n')
        self.assertNotEqual(hue(), first)
        # Nothing else happens in the pane
        self.assertTrue(drawn(hue()))

    def test_an_agents_message_and_its_colour(self):
        import subprocess
        sid, path = self.from_.sid(), '/tmp/claude-1000/somewhere/deep/two.txt'
        threads = self.server.home/'.claude/fleet/t3-threads'
        threads.mkdir(parents=True, exist_ok=True)
        (threads/f'{sid}.json').write_text(json.dumps(dict(name='Anna w2', sid=sid)))
        hue = subprocess.run(['bash', REPO/'bin/cc-colour', '--ansi', sid], capture_output=True,
                             text=True, check=True).stdout.strip()
        t = self.server.start(f'[from anna-w2] finished: Done, in `{path}`.', 'Told')
        self.assertTrue(settled(t))
        u = self.ui(t.id, size=(30, 100))
        seen, feed = [], u.screen.feed
        u.screen.feed = lambda text: (seen.append(text), feed(text))
        u.until('← @anna-w2 finished')
        u.until('  Done, in two.txt.')
        self.assertTrue(wait_until(lambda: u.pump(.1) or f'{hue}@anna-w2' in ''.join(seen), 5))
        y = next(y for y, row in enumerate(u.screen.text().split('\n')) if 'in two.txt' in row)
        u.send(f'\x1b[<0;14;{y + 1}M\x1b[<0;14;{y + 1}m')
        u.until('copied path')
        self.assertIn(base64.b64encode(path.encode()).decode(), ''.join(seen))
        self.assertEqual(u.screen.unknown, [])

    def test_the_header_and_a_new_thread_on_the_folders_account(self):
        u = self.ui(self.from_.id, size=(30, 120))
        u.until('@on-personal   personal, not work ')
        u.send('/new Where am I\r')
        u.until('repo · work · Opus 5.6 · medium')
        u.send('\r')
        u.until(lambda s: '@where-am-i  work ' in s and 'Echo: Where am I' in s, 20)
        u.send('/new And now\r')
        # Before the panel can know: the worker finds out
        u.send('\r')
        u.until(lambda s: '@and-now  work ' in s and 'Echo: And now' in s, 20)
        u.send('/new\r')
        u.until('repo · work')
        u.send('\t\tpersonal\r')
        u.until('repo · personal · Opus 5.6 · medium')
        u.send('Here then\r')
        u.until(lambda s: '@here-then   personal, not work ' in s and 'Echo: Here' in s, 20)
        self.assertEqual(u.screen.unknown, [])

    def test_back_on_an_account_it_had(self):
        """T3 resumes the session it has there, and what warns of a cold one knows which"""
        import shutil
        import subprocess
        import t3_safety
        t, client = self.server.start('hello', 'There and back'), self.server.client
        self.assertTrue(settled(t))
        first, here = t.sid(), t.thread['modelSelection']
        client.set_model(t.id, dict(here, instanceId='claudeAgent_work'))
        self.assertTrue(wait_until(lambda: t.thread['modelSelection'] != here))
        self.assertEqual(t.next_session()[0], first, 'it was never there')
        u = self.ui(t.id, size=(30, 120))
        u.until('Echo: hello')
        u.send('over there\r')
        u.until('Echo: ')
        self.assertTrue(wait_until(lambda: len(t.runs) == 2 and settled(t)))
        second = t.sid()
        self.assertNotEqual(first, second)
        u.send('/model\r')
        u.until('Claude work')
        u.send('opus personal\r')
        u.until('Back to its Claude session, given what it missed · enter again')
        time.sleep(.7)  # sooner, it is taken for a key held down
        u.send('\r')
        u.until('Now Opus')
        self.assertTrue(wait_until(lambda: t.thread['modelSelection']['instanceId'] == 'claudeAgent'))
        self.assertEqual((t.sid(), t.next_session()[0]), (second, first))
        t3_safety.guard(t)()
        with tempfile.TemporaryDirectory() as tmp:
            # As it is two hours later, on a copy
            old = Path(tmp)/'t3'
            shutil.copytree(self.server.base, old, ignore=shutil.ignore_patterns('*.log', '*.sock'))
            subprocess.run([os.environ['T3_TEST_SQLITE'], old/'userdata/statev2.sqlite',
                            "update orchestration_v2_projection_runs set completed_at = "
                            "strftime('%Y-%m-%dT%H:%M:%SZ', completed_at, '-2 hours') "
                            f"where provider_instance_id = 'claudeAgent' and thread_id = '{t.id}'"],
                           check=True)
            (self.server.bin/'sqlite3').symlink_to(os.environ['T3_TEST_SQLITE'])
            got = subprocess.run([REPO/'bin/cc-t3', 'send', t.id, 'x'], capture_output=True,
                                 text=True, env=dict(self.server.env, T3CODE_HOME=str(old)))
            self.assertIn('is cold: waking it', got.stderr)
        u.send('back again\r')
        u.until('back again')
        self.assertTrue(wait_until(lambda: len(t.runs) == 3 and settled(t)))
        self.assertEqual(t.sid(), first)

    def test_a_name_that_is_taken(self):
        import fcntl
        path = self.server.home/'.claude/fleet/t3-finish/names'
        path.parent.mkdir(parents=True, exist_ok=True)
        u = self.ui(self.from_.id, size=(30, 120))
        u.until('@on-personal')
        with path.open('w') as lock:
            # As cc-spawn does between reading the names and having its thread
            fcntl.flock(lock, fcntl.LOCK_EX)
            u.send('/new On personal\r')
            u.until('enter starts')
            u.send('\r')
            u.until('● starting')
            u.pump(1.5)
            self.assertIn('● starting', u.screen.text())
        u.until(lambda s: '@on-personal-2' in s and 'Echo: On personal' in s, 20)

    def test_a_paused_account_starts_nothing(self):
        limits = self.server.home/'.claude/account-limits'
        self.addCleanup(limits.unlink)
        limits.write_text(f'work {self.server.repo} no-spawn\nwork * 5h 99 90\n')
        u = self.ui(self.from_.id, size=(30, 120))
        u.until('@on-personal')
        u.send('/new Not today\r\r')
        u.until('Not started: new work sessions are paused here')
        u.until('❯ Not today')
        u.pump(1)
        self.assertNotIn('Not today', '\n'.join(self.server.prompts()))
        limits.write_text('personal * no-spawn\n')
        u.send('\r')
        u.until(lambda s: '@not-today  work ' in s and 'Echo: Not today' in s, 20)
        self.assertEqual('\n'.join(self.server.prompts()).count('Not today'), 1)

    def test_no_provider_for_the_folders_account(self):
        accounts = self.server.home/'.claude/accounts'
        was = accounts.read_text()
        self.addCleanup(accounts.write_text, was)
        accounts.write_text(f'personal ~/.claude a@example.invalid *\n'
                            f'third ~/.claude-third c@example.invalid {self.server.repo}\n')
        u = self.ui(self.from_.id, size=(30, 160))
        u.until('@on-personal')
        u.send('/new Who pays\r\r')
        u.until('enter starts it on personal')
        u.until('❯ Who pays')
        time.sleep(.7)  # sooner, it is taken for a key held down
        u.send('\r')
        u.until(lambda s: 'personal, not third' in s and 'Echo: Who pays' in s, 20)


class Talking(Case):
    def open(self, title, text='hello', **kw):
        t = self.server.start(text, title, **kw)
        u = self.ui(t.id)
        return t, u

    def test_send_streams_and_reaches_t3_once(self):
        t, u = self.open('Send')
        u.until('Echo: hello')
        u.send('two\x1b\rlines $(exit 1)\r')
        u.until('Echo: two')
        self.assertTrue(settled(t))
        self.assertEqual(texts(t), ['hello', 'Echo: hello', 'two\nlines $(exit 1)',
                                    'Echo: two\nlines $(exit 1)'])
        sent = [i for i in t.items() if i['type'] == 'user_message'][-1]
        self.assertEqual(sent['createdBy'], 'user')

    def test_a_draft_through_a_streaming_reply_then_queue_take_back_and_stop(self):
        t, u = self.open('Stream')
        u.until('Echo: hello')
        u.send('slow\r')
        u.until('part 2.')
        self.assertNotIn('part 50.', u.screen.text())
        u.send('my draft')
        u.until('part 9.')
        self.assertIn('❯ my draft', u.screen.text())
        u.send('\t')
        u.until(lambda s: '❯ my draft' in s and '⎿  Queued' in s)
        self.assertIn('Working', u.screen.text())
        u.until('❯ Press up to edit queued messages')
        u.send('\x1b[A')
        u.until(lambda s: '❯ my draft' in s and '⎿  Queued' not in s)
        self.assertTrue(wait_until(lambda: not t.queued()))
        u.send('\t')
        u.until(lambda s: '❯ my draft' in s and '⎿  Queued' in s)
        u.send('\x1b')
        # What was queued does not start by itself after a stop
        u.until(lambda s: 'Stopped' in s and 'Queue held' in s)
        time.sleep(0.5)
        self.assertNotIn('Echo: my draft', texts(t))
        u.send('\x1bq')
        u.until('Echo: my draft')
        self.assertEqual(self.server.prompts(t.sid()).count('my draft'), 1)

    def test_esc_right_after_enter(self):
        """With a turn running it holds the message; with none it stops the one that starts"""
        t = self.server.start('hello', 'Second thoughts')
        assert settled(t)
        u = self.ui(t.id, size=(30, 100))
        u.until('Echo: hello')
        for n, wait in enumerate((0, .02, .1, .3)):
            before = len(t.runs)
            u.send(f'slower {n}\r')
            u.pump(wait)
            u.send('\x1b')
            self.assertTrue(wait_until(lambda: len(t.runs) > before and not t.active(), 15), wait)
            u.until(lambda s: 'Stops as soon' not in s and 'Stopping' not in s and '● idle' in s)
            self.assertEqual(max(t.runs.values(), key=lambda r: r['ordinal'])['status'],
                             'interrupted', wait)
            # Either the agent has read it or it is back in the box, and never both
            end = time.time() + 3.5
            while time.time() < end:
                u.pump(.05)
            back = f'slower {n}' in re.split(r'─{9,}', u.screen.text())[-2]
            # T3 puts what an earlier turn never got in front of it, as history
            read = self.server.read(t.sid())
            self.assertEqual(sum(x.split('\n')[-1] == f'slower {n}' for x in read) + back, 1,
                             (wait, back, [x[-300:] for x in read[-2:]]))
            if back:
                u.send('\x03')
                u.until('❯ Message')
        for n, wait in enumerate((0, .02, .1, .3)):
            u.send(f'slower again {n}\r')
            self.assertTrue(wait_until(lambda: t.active(), 15))
            u.until('Working')
            u.send(f'held {n}\t')
            u.pump(wait)
            u.send('\x1b')
            u.until(lambda s: f'❯ held {n}' in s and '⎿  Queue held' in s, 15)
            self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active()), wait)
            u.pump(.7)
            self.assertIsNone(t.active())
            self.assertEqual([bool(r.get('queueHeld')) for r in t.queued()], [True])
            u.send('\x1b[A')
            u.until(lambda s: f'❯ held {n}' in s and '⎿  Queue held' not in s)
            u.send('\x03')
            self.assertTrue(wait_until(lambda: not t.queued()))
        self.assertNotIn('held', ' '.join(self.server.prompts(t.sid())))

    def test_a_long_paste_is_folded_and_arrives_whole(self):
        log = '\n'.join(f'{n}: some log' for n in range(60))
        t, u = self.open('Folded')
        u.until('Echo: hello')
        u.send(f'see \x1b[200~{log}\x1b[201~ ok')
        u.until('see [Pasted text #1 +59 lines] ok')
        files = self.server.home/'.cache/cc-t3-ui'
        self.assertTrue(wait_until(lambda: any(
            json.loads(p.read_text()).get('draft') == f'see {log} ok' for p in files.glob('*.json'))))
        u.close(signal.SIGKILL)
        u = self.ui(t.id)
        u.until('see [Pasted text #1 +59 lines] ok')
        u.send('\r')
        self.assertTrue(wait_until(lambda: f'see {log} ok' in texts(t), 20))
        u.until(lambda s: '❯ see [Pasted text #1 +59 lines] ok' in s and '59: some log' not in s)

    def test_pasted_tabs_arrive(self):
        t = self.server.start('hello', 'Tabs')
        assert settled(t)
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('\x1b[200~if x:\n\tgo()\x1b[201~')
        u.until('      go()')
        u.send('\r')
        self.assertTrue(wait_until(lambda: 'if x:\n\tgo()' in self.server.prompts(t.sid())))
        self.assertEqual(u.screen.unknown, [])

    def test_words_after_an_at_and_a_paste_over_help(self):
        t = self.server.start('hello', 'Not a name')
        assert settled(t)
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('@')
        u.until('Agents and files')
        u.send('src/foo.py fix it')
        u.until('❯ @src/foo.py fix it')
        u.send('\x03')
        u.until('❯ Message')
        for opens, seen in (('/help\r', 'any key'), ('\x0e', 'No messages yet')):
            u.send(opens)
            u.until(seen)
            u.send('\x1b[200~pasted\x1b[201~')
            u.until(lambda s: '❯ pasted' in s and seen not in s)
            u.send('\x03')
            u.until('❯ Message')
        self.assertEqual(u.screen.unknown, [])

    def test_all_that_is_queued_comes_back_to_edit(self):
        t, u = self.open('Back')
        u.until('Echo: hello')
        u.send('slower\r')
        u.until('part 2.')
        for text in ('one', 'two'):
            u.send(text + '\t')
        u.send('three')
        # The last may still be on its way
        u.send('\x1b[A')
        u.until(lambda s: re.search(r'❯ one *\n +two *\n +three', s) and '⎿' not in s)
        self.assertEqual(t.queued(), [])
        u.send('\t')
        u.until(lambda s: re.search(r'❯ one *\n +two *\n +three *\n +⎿  Queued', s))
        self.assertTrue(wait_until(lambda: len(t.queued()) == 1))
        u.send('\x18\x13')
        self.assertTrue(wait_until(
            lambda: 'one\ntwo\nthree' in self.server.prompts(t.sid()), 10))
        self.assertEqual(u.screen.unknown, [])

    def ended_while_it_comes_back(self, title, end):
        """Up, and the window ends a moment later: each message is in the queue or in the box"""
        t = self.server.start('slower', title)
        self.assertTrue(wait_until(t.active, 15))
        u = self.ui(t.id)
        u.until('part ')
        for n, wait in enumerate((0, .005, .02, .06, .2)):
            said = [f'one {n}', f'two {n}']
            for text in said:
                u.send(text + '\t')
            self.assertTrue(wait_until(lambda: len(t.queued()) == 2),
                            (wait, len(t.queued()), u.screen.text()))
            u.until(lambda s: f'❯ two {n}' in s)
            u.send('\x1b[A')
            time.sleep(wait)
            end(u)
            u = self.ui(t.id)
            u.until(lambda s: '● working' in s and 'part ' in s)
            u.pump(.5)
            queued = [t.messages[r['userMessageId']]['text'] for r in t.queued()]
            box = re.split(r'─{9,}', u.screen.text())[-2]
            self.assertEqual([queued.count(text) + box.count(text) for text in said], [1, 1],
                             (wait, queued, u.screen.text()))
            for run in t.queued():
                self.server.client.command('queued-run.cancel', threadId=t.id, runId=run['id'])
            self.assertTrue(wait_until(lambda: not t.queued()), wait)
            if '❯ Message' not in u.screen.text() and 'Press up' not in u.screen.text():
                u.send('\x03')
            u.until('❯ Message')

    def test_killed_while_it_comes_back(self):
        self.ended_while_it_comes_back('Killed there', lambda u: u.close(signal.SIGKILL))

    def test_left_while_it_comes_back(self):
        def leave(u):
            u.send('\x04')
            u.pump(.3)
            u.close(signal.SIGTERM)
        self.ended_while_it_comes_back('Left there', leave)

    def test_t3_gives_the_same_answer_twice(self):
        """What taking back rests on when an answer was lost"""
        t = self.server.start('slower', 'Twice')
        self.assertTrue(wait_until(t.active, 15))
        client = self.server.client
        client.command('message.dispatch', threadId=t.id, messageId=new_id(), text='later',
                       attachments=[], dispatchMode={'type': 'queue_after_active'},
                       createdBy='user', creationSource='web')
        self.assertTrue(wait_until(t.queued))
        run = t.queued()[0]['id']
        for cid, asks in (('cc-t3-ui:' + new_id(), 2), ('cc-t3-ui:' + new_id(), 0)):
            for _ in range(asks):
                client.command('queued-run.cancel', cid, threadId=t.id, runId=run)
            if not asks:
                for _ in range(2):
                    with self.assertRaises(T3Error):
                        client.command('queued-run.cancel', cid, threadId=t.id, runId=run)

    def test_what_t3_says_to_moving_a_message_up(self):
        """After the one no it is in a turn, after the other it still waits"""
        t = self.server.start('hello', 'Moved up')
        self.assertTrue(settled(t))
        client, ended = self.server.client, t.ordered()[-1]['id']
        send = lambda text: client.command(
            'message.dispatch', threadId=t.id, messageId=new_id(), text=text, attachments=[],
            dispatchMode={'type': 'queue_after_active'}, createdBy='user', creationSource='web')
        send('slower')
        self.assertTrue(wait_until(lambda: 'slower' in self.server.prompts(t.sid()), 15))
        send('later')
        self.assertTrue(wait_until(t.queued))
        run, now = t.queued()[0]['id'], t.active()['id']
        up = lambda target: client.command('queued-message.promote-to-steer', threadId=t.id,
                                           queuedRunId=run, targetRunId=target)
        with self.assertRaises(T3Error) as no:
            up(ended)
        self.assertFalse(str(no.exception).endswith(GONE_IN), no.exception)
        self.assertEqual([r['id'] for r in t.queued()], [run])
        up(now)
        with self.assertRaises(T3Error) as no:
            up(now)
        self.assertTrue(str(no.exception).endswith(GONE_IN), no.exception)
        self.assertTrue(wait_until(lambda: 'later' in self.server.prompts(t.sid())))
        self.assertEqual(self.server.prompts(t.sid()).count('later'), 1)

    def test_a_message_sends_the_held_ones_too(self):
        t = self.server.start('hello', 'Held too')
        self.assertTrue(settled(t))
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('slow\r')
        self.assertTrue(wait_until(lambda: 'slow' in self.server.prompts(t.sid()), 15))
        u.until('Working')
        u.send('first held\t')
        u.until(lambda s: '❯ first held' in s and '⎿  Queued' in s)
        u.send('\x1b')
        u.until('Queue held · alt-q or a new message sends it')
        u.send('and this\r')
        u.until('Echo: and this')
        u.until('Echo: first held')

    def test_closed_or_left_right_after_the_last_enter(self):
        said = ['slower then close', 'one more', 'the last']
        other = self.server.start('hello', 'Goes on here')
        for way in ('closed', 'left'):
            t = self.server.start('hello', f'At once {way}')
            self.assertTrue(settled(t))
            u = self.ui(t.id)
            u.until('Echo: hello')
            for text in said:
                u.send(text + '\r')
            u.send('\x04' if way == 'closed' else '\x10goes on\r')
            if way == 'closed':
                self.assertEqual(u.close(), 0)
            else:
                u.until('Goes on here')
            # Before the slow turn is over: it was given them
            self.assertTrue(wait_until(lambda: self.server.prompts(t.sid())[1:] == said, 10),
                            (way, self.server.prompts(t.sid())))
        self.assertEqual(self.server.prompts(other.sid()), ['hello'])

    def test_what_a_stopped_turn_had_not_read(self):
        """Claude goes on to what waits by itself. What never reached it comes back, and is not
        sent again unasked"""
        t = self.server.start('hello', 'Not read')
        self.assertTrue(settled(t))
        u = self.ui(t.id)
        u.until('Echo: hello')
        read = lambda: self.server.read(t.sid())

        def given(turn, *texts):
            u.send(turn + '\r')
            self.assertTrue(wait_until(lambda: turn in read(), 15))
            # ctrl-enter leaves a turn that has only just begun
            self.assertTrue(wait_until(lambda: u.pump(.02) or t.active() and any(
                i['type'] == 'assistant_message' and i.get('runId') == t.active()['id']
                for i in t.turnItems.values()), 15))
            for text in texts:
                u.send(text + '\r')
            self.assertTrue(wait_until(lambda: u.pump(.02) or sorted(texts) == sorted(
                i['text'] for i in t.turnItems.values()
                if i.get('text') in texts and i['status'] == 'pending')))

        def wait(seconds):
            end = time.time() + seconds
            while time.time() < end:
                u.pump(.05)
        box = lambda: re.split(r'─{9,}', u.screen.text())[-2]
        for texts, back in ((('a first', 'a second'), ''), (('lost one', 'a third'), 'lost one')):
            given(f'slower {texts[0]}', *texts)
            u.send('\x1b')
            u.until('Not answered: the turn was stopped first')
            u.until(lambda s: '● idle' in s)
            wait(3.5)
            self.assertEqual(box().split(), f'❯ {back or "Message"}'.split())
            self.assertNotIn('Resend it if needed', u.screen.text())
            self.assertEqual([read().count(text) for text in texts], [text != back for text in texts])
            u.send('\x03')
            u.until(lambda s: '❯ Message' in s)
        for n, (text, now) in enumerate((('before that', 'and now'), ('lost two', 'then now'))):
            given(f'slower two {n}', text)
            u.send(now + '\x18\x13')
            lost = text.startswith('lost')
            want = [text] * (not lost) + [now]
            self.assertTrue(wait_until(lambda: u.pump(.05) or any(
                x.endswith(now) for x in read()), 15), read()[-4:])
            wait(3.5)
            got = read()[read().index(f'slower two {n}') + 1:]
            self.assertEqual([x.split('\n')[-1] for x in got], want)
            self.assertEqual(box().split(), f'❯ {text if lost else "Message"}'.split())
            self.assertFalse(t.queued() or t.active())
            u.send('\x03')
            u.until(lambda s: '❯ Message' in s)
        given('slower three', 'the last')
        u.send('\x18\x13')
        u.until('it has your message and reads it next')
        self.assertTrue(t.active())

    def test_held_ones_go_in_before_what_is_sent_after_them(self):
        for keys, more in (('one more\rand another\r', ['one more', 'and another']),
                           ('\x1bq', [])):
            t = self.server.start('hello', 'Held first')
            self.assertTrue(settled(t))
            u = self.ui(t.id)
            u.until('Echo: hello')
            u.send('slow\r')
            self.assertTrue(wait_until(lambda: 'slow' in self.server.prompts(t.sid()), 15))
            u.until('Working')
            held = ['slower held', 'second held', 'third held']
            for text in held:
                u.send(text + '\t')
                u.until(f'❯ {text}')
            self.assertTrue(wait_until(lambda: len(t.queued()) == 3))
            u.send('\x1b')
            u.until('Queue held · alt-q or a new message sends it')
            u.until(lambda s: '● idle' in s)
            u.send(keys)
            read = lambda: self.server.prompts(t.sid())[2:]
            for _ in range(100):
                u.pump(.05)
                if len(read()) >= len(held + more):
                    break
            self.assertEqual(read(), held + more)
            self.assertEqual(len([r for r in t.runs.values() if r['status'] == 'running']), 1)
            u.close(signal.SIGTERM)

    def test_the_lists_over_the_box(self):
        skill = self.server.repo/'.claude/skills/deploy/SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('---\nname: deploy\ndescription: Ship it to the test server\n---\nx')
        (self.server.repo/'src').mkdir()
        (self.server.repo/'src/gear box.zig').write_text('')
        (self.server.repo/'src/gear.zig').write_text('')
        t, u = self.open('Lists')
        u.until('Echo: hello')
        u.send('/dep')
        u.until(' ❯ /deploy  Ship it to the test server')
        u.send('\r')
        u.until('❯ /deploy')
        u.send('now\r')
        self.assertTrue(wait_until(lambda: '/deploy now' in self.server.prompts(t.sid())))
        u.until('Echo: /deploy now')
        u.send('read @gear')
        u.until(' ❯ src/gear.zig')
        u.send('\x1b[B\t')
        u.until('❯ read @"src/gear box.zig"')
        u.send('first\r')
        u.until('Echo: read @"src/gear box.zig" first')
        u.send('a draft\x12ship')
        u.until('No matches')
        u.send('\x15deploy')
        u.until(' ❯ /deploy now')
        u.send('\r')
        u.until(lambda s: '❯ /deploy now' in s and 'Sent here' not in s)
        u.send('\x15/mod')
        u.until('/model ')
        u.send('\x1b')
        u.until(lambda s: '❯ /mod' in s and '/model ' not in s)
        self.assertEqual(self.server.prompts(t.sid()),
                         ['hello', '/deploy now', 'read @"src/gear box.zig" first'])
        self.assertEqual(u.screen.unknown, [])

    def test_address_a_second_thread(self):
        target = self.server.start('hello', 'Only Recipient')
        self.assertTrue(settled(target))
        source, u = self.open('Dispatch')
        u.until('Echo: hello')
        u.send('@Only Recipient')
        u.until(lambda s: re.search(f'only-recipient +t3:{target.id[-6:]} +T3 turn', s))
        u.send('\r')
        u.until('To only-recipient')
        u.send('please review\r')
        u.until('To only-recipient · accepted by T3', 20)
        self.assertTrue(wait_until(lambda: any('please review' in text
                                              for text in texts(target)), 10))
        self.assertTrue(settled(target))
        self.assertEqual(sum('please review' in item.get('text', '')
                             for item in target.items() if item['type'] == 'user_message'), 1)
        self.assertEqual(texts(source), ['hello', 'Echo: hello'])

    def test_detach_leaves_the_turn_running(self):
        t, u = self.open('Detach')
        u.until('Echo: hello')
        u.send('slower\r')
        u.until('part 1.')
        u.send('\x03\x03')
        self.assertEqual(u.close(), 0)
        self.assertEqual(t.state(), 'working')
        u = self.ui(t.id)
        # A loaded machine may already have scrolled part 9 off screen.
        u.until(lambda s: re.search(r'part (9|[1-5][0-9])\.', s))
        # Check the reattached UI itself even if later output has scrolled past.
        u.send('\x1b[H')
        u.until('part 0.')
        u.send('\x1b[<65;1;1M')
        u.until('part 9.')
        u.send('\x1b[F')
        u.until(lambda s: re.search(r'part [1-9][0-9]+\.', s))
        self.assertIn('part 9.', ''.join(texts(t)))
        self.assertTrue(t.active())
        u.send('\x1b')
        u.until('Stopped')

    def test_steering(self):
        t, u = self.open('Steer')
        u.until('Echo: hello')
        u.send('slow\r')
        u.until('part 1.')
        u.send('turn left\r')
        self.assertTrue(wait_until(lambda: 'turn left' in self.server.prompts(t.sid())))
        self.assertEqual((t.active()['ordinal'], t.queued()), (2, []))
        u.pump(0.2)
        u.send('\x1b')
        u.until('Stopped')
        self.assertNotIn('Stops as soon', u.screen.text())

    def test_ctrl_enter_cuts_a_reply_short_and_sends_the_queue(self):
        t, u = self.open('Cut')
        u.until('Echo: hello')
        u.send('slower\r')
        u.until('part 2.')
        u.send('one\t')
        u.until(lambda s: '❯ one' in s and '⎿  Queued' in s)
        u.send('two\x18\x13')
        self.assertTrue(wait_until(
            lambda: {'one', 'two'} <= set(self.server.prompts(t.sid())), 10))
        u.until('● idle')
        self.assertIn('interrupted', [r['status'] for r in t.runs.values()])
        self.assertEqual((t.queued(), u.screen.unknown), ([], []))

    def test_ctrl_enter_leaves_a_command_running_and_sends_the_queue(self):
        t, u = self.open('Kept')
        u.until('Echo: hello')
        u.send('wait\r')
        self.assertTrue(wait_until(lambda: any(
            i['type'] == 'command_execution' for i in t.items())))
        u.until('Bash')
        u.send('one\t')
        u.until(lambda s: '❯ one' in s and '⎿  Queued' in s)
        u.send('two\x18\x13')
        u.until('Moved to the background')
        self.assertTrue(wait_until(
            lambda: {'one', 'two'} <= set(self.server.prompts(t.sid())), 10))
        self.assertNotIn('interrupted', [r['status'] for r in t.runs.values()])

    def test_one_sent_while_the_turn_starts_is_read_in_it(self):
        t, u = self.open('Quick')
        u.until('Echo: hello')
        for n, wait in enumerate((0, .02, .1, .3)):
            u.send(f'slow {n}\r')
            u.pump(wait)
            u.send(f'turn {n}\r')
            self.assertTrue(wait_until(
                lambda: f'turn {n}' in self.server.prompts(t.sid()), 5), wait)
            self.assertIsNotNone(t.active(), wait)
            u.send('\x1b')
            # The fake answers what it had not read before the stop
            u.until(lambda s: f'Echo: turn {n}' in s and '● idle' in s)

    def test_several_in_a_row_are_read_in_the_order_typed(self):
        """From before the turn runs until it does, which is when T3 takes them in two ways"""
        t, u = self.open('In a row')
        u.until('Echo: hello')
        said = [f'm{n}' for n in range(6)]
        for text in ('slower', *said):
            u.send(text + '\r')
            u.pump(.05)
        got = lambda: [p for p in self.server.prompts(t.sid()) if p in said]
        wait_until(lambda: len(got()) >= len(said), 20)
        self.assertEqual(got(), said)
        self.assertEqual(len([r for r in t.runs.values() if r['status'] != 'cancelled']), 2)

    def test_a_message_moves_a_running_command_to_the_background(self):
        t, u = self.open('Moved')
        u.until('Echo: hello')
        u.send('wait\r')
        self.assertTrue(wait_until(lambda: any(
            i['type'] == 'command_execution' for i in t.items())))
        u.send('how far\r')
        u.until('Moved to the background', 10)
        self.assertEqual(len([r for r in t.runs.values() if r['status'] != 'cancelled']), 2)

    def test_open_in_a_terminal_is_refused_and_the_text_kept(self):
        t, u = self.open('Held')
        u.until('Echo: hello')
        self.assertTrue(settled(t))
        path = self.server.home/'.claude/sessions/1.json'
        path.write_text(json.dumps({'pid': os.getpid(), 'sessionId': t.sid(), 'entrypoint': 'cli'}))
        self.addCleanup(path.unlink)
        u.send('not now\r')
        u.until('open in a terminal')
        self.assertIn('❯ not now', u.screen.text())
        self.assertEqual(len(texts(t)), 2)

    def test_escape_sequences_in_a_reply(self):
        t, u = self.open('Escape', 'escape')
        u.until('before after txet')
        self.assertEqual(u.screen.unknown, [])


# It reads lines, so it works only with the terminal as a shell leaves it
AN_EDITOR = """#!/usr/bin/env python3
import os, sys, termios
path = sys.argv[-1]
text = open(path).read()
lines = bool(termios.tcgetattr(0)[3] & termios.ICANON)
print('\\x1b[?1049h\\x1b[2J\\x1b[HEDITOR', sys.argv[1:-1], lines, os.getcwd())
print('<' + text + '>', flush=True)
for line in sys.stdin:
    word, _, rest = line.rstrip('\\n').partition(' ')
    if word == 'put':
        text = rest.replace('|', chr(10))
    elif word == 'more':
        text = text.rstrip('\\n') + rest + chr(10)
    elif word == 'gone':
        os.unlink(path)
    if word in ('write', 'done'):
        open(path, 'w').write(text)
    print('did', word, flush=True)
    if word in ('done', 'quit', 'fail', 'gone'):
        print('\\x1b[?1049l', end='', flush=True)
        sys.exit(word == 'fail')
"""


class InOwnEditor(Case):
    """ctrl-x ctrl-e"""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.editor = cls.server.home/'my-editor'
        cls.editor.write_text(AN_EDITOR)
        cls.editor.chmod(0o755)

    def opened(self, title, *words, size=(30, 100), **env):
        t = self.server.start('hello', title)
        self.assertTrue(settled(t))
        u = self.ui(t.id, size=size, env={'VISUAL': f'{self.editor} -x', **env})
        u.until('Echo: hello')
        for word in words:
            u.send(word)
        return t, u

    def wait(self, u, seconds):
        """pump() ends with the output"""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            u.pump(.05)

    def test_there_and_back(self):
        t, u = self.opened('There', 'first draft')
        u.until('❯ first draft')
        # What is read together with it still counts
        u.send(' of it\x18\x05')
        text = u.until('<first draft of it')
        self.assertIn("EDITOR ['-x'] True", text)
        self.assertNotIn('❯', text)
        message(self.server.client, t.id, new_id(), 'said meanwhile', new_id())
        self.assertTrue(wait_until(lambda: 'Echo: said meanwhile' in texts(t), 15))
        u.resize(24, 80)
        self.wait(u, .5)
        self.assertNotIn('Echo', u.screen.text())
        u.send('put one|\ttwo|three\r')
        u.until('did put')
        u.send('done\r')
        text = u.until('Echo: said meanwhile')
        self.assertRegex(text, r'❯ one\s+two\s+three')
        self.assertNotIn('did', text)
        u.send('\r')
        u.until('only just come here')
        self.wait(u, .8)
        u.send('!')
        u.until('three!')
        u.send('\x1f\x1f')
        u.until('❯ first draft of it')
        self.assertFalse(t.queued())
        self.assertEqual(texts(t).count('said meanwhile'), 1)
        u.send('\x15\x18\x05')
        u.until('<>')
        u.send('put from nothing\rdone\r')
        u.until('❯ from nothing')
        self.wait(u, .8)
        u.send('\r')
        u.until('Echo: from nothing')
        self.assertEqual(texts(t)[-2:], ['from nothing', 'Echo: from nothing'])
        u.send('\x04')
        self.assertEqual(u.close(), 0)
        self.assertEqual(u.screen.modes & {'?1049', '?2004', '?1002', '?1006'}, set())

    def test_an_editor_that_fails(self):
        t, u = self.opened('Fails', 'keep me', '\x18\x05')
        u.until('<keep me')
        u.send('put half done\rwrite\rfail\r')
        u.until(lambda s: '❯ keep me' in s and 'it ended with 1 · ctrl-y has' in s)
        u.send('\x15')
        u.until('❯ Message')
        u.send('\x18\x05')
        u.until('<>')
        u.send('gone\r')
        u.until('its file is gone')
        u.send('kept')
        u.until('❯ kept')
        u.send('\x18\x05')
        u.until('<kept')
        u.send('quit\r')
        u.until('❯ kept')
        u.send('\x18\x05')
        u.until('<kept')
        u.send('put\rdone\r')
        u.until(lambda s: 'Emptied · ctrl-y' in s and '❯ Message' in s)
        u.send('\x19')
        u.until('❯ kept')
        self.assertEqual(len(t.runs), 1)

    def test_the_window_ends_while_it_is_open(self):
        for i, end in enumerate((signal.SIGTERM, signal.SIGHUP, signal.SIGKILL)):
            t, u = self.opened(f'Ends {i}', 'the draft', '\x18\x05')
            u.until('<the draft')
            u.send('put saved there|and more\rwrite\r')
            u.until('did write')
            self.wait(u, .8)  # drafts are written twice a second
            u.close(end)
            u = self.ui(t.id)
            u.until('❯ the draft')
            u.send('\x15')
            u.until('❯ Message')
            u.send('\x1b[A')
            u.until('❯ saved there')

    def test_words_not_even_saved_when_the_window_closes(self):
        """nano writes them to a file of its own as it is killed, vim to its swap file"""
        tried = 0
        for name, keys in ('nano', ''), ('vim', 'i'):
            if not shutil.which(name):
                continue
            tried += 1
            t, u = self.opened(f'Unsaved {name}', 'the draft', '\x18\x05',
                               VISUAL=name, TERM='xterm-256color')
            self.wait(u, 1.5)
            u.send(keys + 'not saved, ')
            self.wait(u, .5)
            # What the terminal does as it closes: everyone in front gets it
            os.killpg(os.tcgetpgrp(u.fd), signal.SIGHUP)
            u.close()
            u = self.ui(t.id)
            u.until('❯ the draft')
            u.send('\x15')
            u.until('❯ Message')
            u.send('\x1b[A')
            if name == 'nano':
                u.until('❯ not saved, the draft')
            else:
                u.until('[vim left unsaved text in')
                kept, = (self.server.home/'.cache/cc-t3-ui/edits').glob('*/.message.md.swp')
                self.assertIn(b'not saved, the draft', kept.read_bytes())
        self.assertTrue(tried)

    def test_images_come_back_as_images(self):
        import t3_images
        from t3_pictures import PNG
        picture = self.server.home/'shot.png'
        picture.write_bytes(PNG)
        t, u = self.opened('Pictures', 'see ', f'\x1b[200~{picture}\x1b[201~', ' there')
        u.until('❯ see [Image 1] there')
        u.send('\x18\x05')
        u.until('<see [Image 1] there')
        u.send('put look: [Image 1], not [Image 2]\rdone\r')
        u.until('❯ look: [Image 1], not [Image 2]')
        self.wait(u, .8)
        u.send('\r')
        self.assertTrue(wait_until(lambda: len(t.runs) == 2 and not t.active(), 15))
        sent = [i for i in t.items() if i['type'] == 'user_message'][-1]
        self.assertEqual(len(sent['attachments']), 1)
        self.assertIn('look: [Image 1], not [Image 2]', sent['text'])

    def test_the_first_message_of_a_new_thread(self):
        t, u = self.opened('Before', '/new\r')
        u.until('enter starts')
        u.send('my story')
        u.until('my story')
        u.send('\x18\x05')
        self.assertIn(str(self.server.repo), u.until('<my story'))
        u.send('more , told in full\rdone\r')
        u.until('my story, told in full')
        self.assertNotIn('T3 threads', u.screen.text())
        self.wait(u, .8)
        u.send('\r')
        u.until('Echo: my story, told in full', 20)

    def test_only_the_shell_knows_the_editor(self):
        home = self.server.home/'shell-home'
        home.mkdir()
        shell = home/'sh'
        shell.write_text(f'#!/bin/sh\necho hello from rc\n'
                         f'export VISUAL="{self.editor} -y" PATH="$PATH:/only/there"\n'
                         f'shift; exec /bin/sh -c "$1"\n')
        shell.chmod(0o755)
        t, u = self.opened('Asked', 'words', VISUAL='', EDITOR='', SHELL=str(shell))
        u.send('\x18\x05')
        self.assertIn("['-y']", u.until('<words'))
        u.send('quit\r')
        u.until('❯ words')
        t, u = self.opened('Unknown', 'words', VISUAL='/no/such -x', EDITOR='', SHELL='/bin/false')
        u.send('\x18\x05')
        u.until('No editor: /no/such is not there')
        u.until('❯ words')


class Questions(Case):
    SOON, HERE = 'You can answer in a moment', '↑↓ to move'

    def asks(self, word, title, **kw):
        t = self.server.start(word, title, **kw)
        return t, self.ui(t.id)

    def answers(self, t):
        self.assertTrue(settled(t))
        return next(iter(t.runtimeRequests.values()))['answers']

    def test_typing_and_sending_never_answer(self):
        t, u = self.asks('ask', 'Ask')
        u.until(self.SOON)
        # Digits and enter in the box are a message, queued behind the question
        u.send('2\r')
        u.until('⎿  Queued · sent after this turn')
        self.assertEqual(len(t.pending()), 1)
        u.send('draft')
        u.until('Send or clear')
        time.sleep(1)
        u.send('1')
        u.until('❯ draft1')
        self.assertEqual(len(t.pending()), 1)
        u.send('\x7f\t')
        u.until('esc back')
        u.send('2')
        u.until('❯ 2. Blue')
        self.assertEqual(len(t.pending()), 1)
        u.send('\r')
        u.until('Echo: 2')
        self.assertIn('❯ draft', u.screen.text())
        self.assertEqual(self.answers(t), {'Which colour?': 'Blue'})

    def test_keys_held_down_as_it_pops_up_answer_nothing(self):
        for word in ('ask', 'approve'):
            t = self.server.start('hello', word, mode='approval-required')
            self.assertTrue(settled(t))
            u = self.ui(t.id)
            u.until('Echo: hello')
            u.send(word + '\r')
            after = 0
            while after < 50:
                u.send('\r')
                u.pump(0.03)
                after += bool(t.pending())
            self.assertEqual(len(t.pending()), 1)
            u.until(self.HERE)
            u.send('\r')
            self.assertTrue(wait_until(lambda: not t.pending()))

    def test_a_digit_at_once(self):
        t, u = self.asks('ask', 'Digit')
        text = u.until(self.HERE)
        self.assertNotIn('❯ Mess', text)
        u.send('2')
        self.assertEqual(self.answers(t), {'Which colour?': 'Blue'})
        u.until('❯ Message')

    def test_an_answer_in_words(self):
        t, u = self.asks('ask', 'Words')
        u.until(self.HERE)
        u.send('3')
        u.until('❯ 3.')
        u.send('dark green 2\r')
        self.assertEqual(self.answers(t), {'Which colour?': 'dark green 2'})

    def test_a_form_is_kept_and_can_go_back(self):
        t, u = self.asks('form', 'Form')
        text = u.until(self.HERE)
        self.assertEqual((text.count('Apple'), text.count('Which fruit?')), (1, 1))
        u.send(' \x1b[B\x1b[B\r')
        u.until(lambda s: s.count('[✓]') == 2)
        u.send('\t')
        u.until('tab to answer')
        self.assertEqual(u.screen.text().count('[✓]'), 2)
        u.send('\t')
        u.until(self.HERE)
        u.send('\x1b[C')
        u.until('Which size?')
        self.assertIn('Fruit ✓', u.screen.text())
        u.send('2')
        u.until('Submit answers')
        for back in ('\x1b[D', '\x1b[Z'):
            u.send(back)
            u.until('❯ 2. Large ✓')
            u.send('\x1b[C')
            u.until('Size: Large')
        self.assertEqual(len(t.pending()), 1)
        u.send('\r')
        self.assertEqual(self.answers(t),
                         {'Which fruit?': ['Apple', 'Plum'], 'Which size?': 'Large'})

    def test_choices_and_words_together(self):
        t, u = self.asks('form', 'Both')
        u.until(self.HERE)
        u.send('24')
        u.until('❯ 24')
        u.send('\x03')
        u.until(self.HERE)
        for key in ('2', '4'):
            u.send(key)
            u.pump(0.1)
        u.until('❯ 4.')
        u.send('fig')
        u.until('[✓] fig')
        u.send('\r')
        u.until('❯    Next')
        u.send('\r')
        u.until('Which size?')
        u.send('1')
        u.until('Fruit: Pear, fig')
        u.send('1')
        self.assertEqual(self.answers(t),
                         {'Which fruit?': ['Pear', 'fig'], 'Which size?': 'Small'})

    def test_answered_elsewhere_while_choosing(self):
        t, u = self.asks('ask', 'Elsewhere')
        u.until(self.HERE)
        self.server.client.command('runtime-request.respond', threadId=t.id,
                                   requestId=t.pending()[0][0]['id'],
                                   answers={'Which colour?': 'Red'})
        u.until('that question is closed')
        u.send('ok')
        u.until('❯ ok')

    def test_permissions(self):
        for title, keys, want in (('Allow', '\r', 'allow'), ('Deny', '\x1b[A\r', 'deny'),
                                  ('Digit', '3', 'deny')):
            t, u = self.asks('approve', title, mode='approval-required')
            u.until(self.SOON)
            self.assertIn('touch danger', u.screen.text())
            u.send('y\x7f')
            u.pump(0.2)
            self.assertEqual(len(t.pending()), 1)
            u.until(self.HERE)
            u.send(keys)
            u.until('Permission: {"behavior": "' + want)

    def test_a_decline_with_words(self):
        t, u = self.asks('approve', 'Words', mode='approval-required')
        u.until(self.HERE)
        u.send('\x1b[A')
        u.until('tab to say why')
        u.send('\t')
        u.until('Decline, and say')
        u.send('use safe instead')
        u.until('Decline, use safe instead')
        self.assertEqual(len(t.pending()), 1)
        u.send('\r')
        u.until('said:')
        self.assertTrue(settled(t))
        request, = t.runtimeRequests.values()
        self.assertEqual((request['decision'], request['feedback']),
                         ('decline', 'use safe instead'))

    def test_keys_from_before_the_window_answer_nothing(self):
        for typed in ('\r', '1\r', 'y\r\r'):
            with self.subTest(typed):
                t = self.server.start('approve', 'Ahead ' + typed.strip(), mode='approval-required')
                self.assertTrue(wait_until(t.pending))
                u = Bang.ahead(self, t, typed)
                u.until('Ahead'.lower())
                end = time.time() + 3
                while time.time() < end:
                    u.pump(.1)
                self.assertEqual((len(t.pending()), len(t.runs)), (1, 1), u.screen.text())
                u.close(signal.SIGTERM)

    def test_a_long_permission_is_read_before_it_is_allowed(self):
        t = self.server.start('approve long', 'Long', mode='approval-required')
        u = self.ui(t.id, size=(20, 70))
        u.until(self.HERE)
        u.until('pgdn for more')
        self.assertNotIn('THE END', u.screen.text())
        for key in ('1', '\r', '\x1b[6~1', '1'):
            u.send(key)
            u.until('Nothing allowed yet')
            u.pump(0.3)
            self.assertEqual(len(t.pending()), 1)
        u.resize(16, 50)
        for n in range(60):
            if 'THE END' in u.screen.text():
                break
            u.send('\x1b[6~' if n % 2 else '\x1b[<65;5;5M')
            u.pump(0.1)
            self.assertEqual(len(t.pending()), 1)
        u.until('enter to select')
        u.send('1')
        # The fake's answer is as long as the command, so its start is above the window
        u.until('"description": "Make a file"')
        self.assertFalse(t.pending())
        self.assertEqual(u.screen.unknown, [])

    def test_an_mcp_servers_own_question(self):
        t, u = self.asks('server always', 'Tickets', mode='approval-required')
        u.until('MCP server Tickets')
        u.until('Close ticket 7?')
        u.until(self.HERE)
        for want in '1. Approve', '2. Always allow this session', '3. Decline', '4. Cancel':
            self.assertIn(want, u.screen.text())
        u.send('3')
        u.until('Server: {"action": "decline"}')
        u.send('server always\r')
        u.until(self.HERE)
        u.send('2')
        u.until('Server: {"action": "accept", "content": {"keep": "once"}}')
        u.send('server always\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == 3 and not t.active()))
        self.assertEqual([r['decision'] for r in t.runtimeRequests.values()],
                         ['decline', 'acceptForSession'])
        # T3 says no to these itself, and the turn goes on
        for kind in 'link', 'form':
            u.send(f'server {kind}\r')
            u.until('Server: {"action": "cancel"}')
            self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active()))
        self.assertEqual(len(t.runtimeRequests), 2)

    def test_a_message_that_starts_with_a_choice_allows_nothing(self):
        said = '1. fix 2 bugs and 1 typo', '2 files are wrong, see point 2'
        t, u = self.asks('approve', 'Meant', mode='approval-required')
        u.until(self.SOON)
        for text in said:
            for ch in text:
                u.send(ch)
                u.pump(0.03)
            u.until('❯ ' + text)
            u.send('\r')
            u.until(lambda s: f'❯ {text}' in s and '⎿  Queued' in s)
        self.assertEqual([r['status'] for r in t.runtimeRequests.values()], ['pending'])
        u.until(self.HERE)
        u.send('1')
        u.until('Permission: {"behavior": "allow')
        u.until('Echo: ' + said[1])
        self.assertEqual([r['status'] for r in t.runtimeRequests.values()], ['resolved'])

    def killed(self, u, t):
        time.sleep(1)
        os.kill(u.pid, signal.SIGKILL)
        u.pump(1)
        u = self.ui(t.id)
        u.until(self.HERE)
        return u

    def test_what_was_filled_in_outlives_the_ui(self):
        t, u = self.asks('ask', 'Killed')
        u.until(self.HERE)
        u.send('3')
        u.until('❯ 3.')
        u.send('dark')
        u.until('❯ 3. dark')
        u = self.killed(u, t)
        u.until('❯ 3. dark')
        u.send('er')
        u.until('❯ 3. darker')
        u.send('\t')
        u.until('tab to answer')
        u.send('\x04')
        self.assertEqual(u.close(), 0)
        u = self.ui(t.id)
        u.until('❯ 3. darker')
        u.send('\r')
        self.assertEqual(self.answers(t), {'Which colour?': 'darker'})

        t, u = self.asks('form', 'Form killed')
        u.until(self.HERE)
        u.send('2')
        u.until('[✓] Pear')
        u.send('\x1b[C')
        u.until('Which size?')
        u = self.killed(u, t)
        u.until('Which size?')
        u.send('2')
        u.until('Fruit: Pear')
        u.send('\r')
        self.assertEqual(self.answers(t), {'Which fruit?': ['Pear'], 'Which size?': 'Large'})

    def test_esc_while_it_asks_takes_two(self):
        for ready in (self.SOON, self.HERE):
            t, u = self.asks('ask', 'Esc')
            u.until(ready)
            u.send('\x1b')
            u.until('esc again')
            self.assertEqual(len(t.pending()), 1)
            u.send('\x1b')
            u.until('Stopped')


class OtherMachine(Case):
    """Its threads in ctrl-p, with a stand-in for ssh and for WezTerm"""

    def setUp(self):
        self.home, self.bin = self.server.home, self.server.home/'.claude/bin'
        self.bin.mkdir(parents=True, exist_ok=True)
        if not (self.bin/'cc-far').exists():
            (self.bin/'cc-far').symlink_to(REPO/'bin/cc-far')
        self.script(self.server.bin/'ssh', r"""echo "$*" >>"$HOME/ssh.log"
[[ -e $HOME/away ]] && { echo 'ssh: no route' >&2; exit 255; }
printf 'mcp:bb-4d5e6f\tsid\tgear-mill\tbusy\twork\t/x/shop\t%s\t2\n' "$(date +%s)"
""")
        self.script(self.bin/'wzcli', """echo "$*" >>"$HOME/mux.log"
case $1 in list) echo '[]' ;; spawn) echo 101 ;; esac
""")
        (self.home/'.config/wezterm').mkdir(parents=True, exist_ok=True)
        (self.home/'.config/wezterm/t3-far').write_text('pc box\n')
        for name in 'away', 'ssh.log', 'mux.log':
            (self.home/name).unlink(missing_ok=True)

    def script(self, path, text):
        path.write_text('#!/bin/bash\n' + text)
        path.chmod(0o755)

    def log(self, name):
        path = self.home/name
        return path.read_text().splitlines() if path.exists() else []

    def test_listed_and_opened_in_a_tab(self):
        t = self.server.start('hello', 'Near')
        u = self.ui(t.id, size=(30, 110), env={'WEZTERM_PANE': '7'})
        u.until('Echo: hello')
        self.assertEqual(self.log('ssh.log'), [])
        u.send('\x10')
        u.until(lambda s: 'gear-mill@pc' in s and 'busy' in s)
        u.send('mill@p')
        u.until(lambda s: 'gear-mill@pc' in s and 'New thread' not in s)
        self.assertEqual(len(self.log('ssh.log')), 1)
        u.send('\r')
        u.until('gear-mill@pc is in a tab of its own')
        self.assertRegex('\n'.join(self.log('mux.log')),
                         r'spawn --pane-id 7 -- .*/cc-far show mcp:bb-4d5e6f\n'
                         r'activate-pane --pane-id 101')
        u.until('Echo: hello')
        self.assertEqual(u.screen.unknown, [])

    def test_away_it_is_said_and_the_rest_works(self):
        (self.home/'away').touch()
        self.server.start('hello', 'Near too')
        u = self.ui('--pick')
        u.until(lambda s: 'pc not reached: ssh: no route' in s and 'Near too' in s)
        u.send('near too\r')
        u.until('Echo: hello')


class Faults(Case):
    def setUp(self):
        self.assertTrue(wait_until(self.server.client.link_up.is_set))

    def test_t3_restarts_under_it(self):
        t = self.server.start('hello', 'Restart')
        u = self.ui(t.id)
        u.until('Echo: hello')
        self.assertTrue(settled(t))
        self.server.down()
        u.until('no link to T3')
        u.send('while down\r')
        u.until('not sent')
        self.assertIn('❯ while down', u.screen.text())
        self.server.up()
        u.until(lambda s: 'no link' not in s and 'Echo: hello' in s, 20)
        u.send('\r')
        # A restarted fake has no transcript to resume, so T3 hands it the history first
        u.until(lambda s: s.rstrip().count('while down') and '❯ Message' in s)
        self.assertTrue(wait_until(lambda: texts(t)[-1].endswith('while down')
                                   and len(texts(t)) == 4))
        self.assertTrue(wait_until(lambda: texts(t).count('while down') == 1))

    def test_a_lost_reply_is_not_a_second_message(self):
        """The link drops after T3 took the command and before it said so"""
        import threading
        from t3_client import Client, Uncertain
        t = self.server.start('hello', 'Lost')
        self.assertTrue(settled(t))
        c = Client(self.server.base)
        c.start()
        self.addCleanup(c.close)
        cid, mid = new_id(), new_id()
        fields = dict(threadId=t.id, messageId=mid, text='once', attachments=[],
                      dispatchMode={'type': 'queue_after_active'}, createdBy='user',
                      creationSource='web')
        c._exit = lambda *a: c.socket.close()
        out = []

        def send():
            try:
                c.command('message.dispatch', cid, **fields)
            except Uncertain as error:
                out.append(error)
        th = threading.Thread(target=send)
        th.start()
        th.join(10)
        self.assertEqual(len(out), 1)
        del c._exit
        self.assertTrue(wait_until(c.link_up.is_set))
        c.command('message.dispatch', cid, **fields)
        self.assertTrue(settled(t))
        self.assertEqual(self.server.prompts(t.sid()).count('once'), 1)

    def test_what_was_on_its_way_when_it_was_killed(self):
        """Taken by T3: gone from the record. Never taken: back in the box"""
        import hashlib
        t = self.server.start('hello', 'Killed')
        self.assertTrue(settled(t))
        root = self.server.home/'.cache/cc-t3-ui'
        root.mkdir(parents=True, exist_ok=True)
        path = root/(hashlib.sha256(f'{self.server.base}\0{t.id}'.encode()).hexdigest()[:32]
                     + '.json')
        path.write_text(json.dumps({'draft': '', 'at': 0, 'sending': [
            {'cid': 'x', 'mid': next(iter(t.messages)), 'text': 'taken'},
            {'cid': 'y', 'mid': new_id(), 'text': 'never taken'}]}))
        u = self.ui(t.id)
        u.until('❯ never taken')
        self.assertNotIn('❯ taken', u.screen.text())
        time.sleep(0.3)
        self.assertEqual(texts(t), ['hello', 'Echo: hello'])


if __name__ == '__main__':
    enter()
    unittest.main()
