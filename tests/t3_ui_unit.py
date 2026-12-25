"""The T3 UI's parts without a server: python3 -B tests/t3_ui_unit.py"""
import collections
import contextlib
import json
import os
import queue
import random
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from unittest.mock import Mock, patch
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO/'fleet'))
os.environ['SSH_CONNECTION'] = 'test'  # a click on a link opens no browser
import t3_bang  # noqa: E402
import t3_client  # noqa: E402
import t3_dial  # noqa: E402
import t3_far  # noqa: E402
import t3_handover  # noqa: E402
import t3_images  # noqa: E402
import t3_input  # noqa: E402
import t3_link  # noqa: E402
import t3_outside  # noqa: E402
import t3_paste  # noqa: E402
import t3_rewind  # noqa: E402
import t3_safety  # noqa: E402
import t3_seek  # noqa: E402
import t3_select  # noqa: E402
import t3_setup  # noqa: E402
import t3_view  # noqa: E402
import t3_spawn  # noqa: E402
import t3_ui  # noqa: E402
import t3_usage  # noqa: E402
import t3_vim  # noqa: E402
from t3_demo import demo_id, sample_id, stamp  # noqa: E402
from t3_input import Editor, Keys  # noqa: E402
from t3_select import CHOSEN, invert  # noqa: E402
from t3_setup import title_of  # noqa: E402
from t3_read import letters  # noqa: E402
from t3_view import (  # noqa: E402
    ANSI, BOLD, DIM, ITALIC, RESET, SOURCE, Shell, Thread, clean, clip, cut, draw, epoch, fit,
    inline, markdown, width, wrap)

# Not whoever runs this: their editorMode would turn typing into commands
t3_vim.SETTINGS = Path(os.devnull)
# Nor their clipboard
t3_images.WINDOWS = Path(os.devnull)/'none'
t3_images.ON_MAC = False
SID = '00000001-0000-4000-8000-000000000000'


class Input(unittest.TestCase):
    def test_keys_however_the_bytes_are_split(self):
        data = ('hé日\r\x1b\r\n\x1b[A\x1b[1;5D\x1b[5~\x1b[<64;3;4M\x1b[13;2u\x1b[99;5u\x03'
                '\x1b[200~a\r\nb\x1b[Ac\x1b[201~z').encode()
        want = [('key', 'enter'), ('key', 'm-enter'), ('key', 'c-j'), ('key', 'up'),
                ('key', 'c-left'), ('key', 'pgup'), ('wheel', -1), ('key', 's-enter'),
                ('key', 'c-c'), ('key', 'c-c'), ('paste', 'a\nb\x1b[Ac')]
        for size in (1, 2, 3, 7, len(data)):
            keys, got = Keys(), []
            for i in range(0, len(data), size):
                got += keys.feed(data[i:i + size])
            text = ''.join(v for k, v in got if k == 'text')
            self.assertEqual(text, 'hé日z')
            self.assertEqual([g for g in got if g[0] != 'text'], want)

    def test_a_lone_escape_waits_for_silence(self):
        keys = Keys()
        self.assertEqual(keys.feed(b'\x1b'), [])
        self.assertEqual(keys.flush(), [('key', 'esc')])
        keys.feed(b'\x1b[200~half')
        self.assertEqual(keys.flush(), [])

    def test_invalid_bytes_do_not_stall(self):
        self.assertEqual(Keys().feed(b'\xff\xfeok'), [('text', 'ok')])

    def test_editing(self):
        e = Editor('one two\nthree')
        e.key('home')
        e.insert('\x1b[31mx')
        self.assertEqual(e.text, 'one two\n[31mxthree')
        e.set('one two')
        e.key('c-w')
        self.assertEqual(e.text, 'one ')
        e.key('c-y')
        self.assertEqual(e.text, 'one two')

    def test_rows_cover_the_text_and_the_cursor_moves_through_them(self):
        e = Editor('日本語日本語 word word word\n\nlast ' + 'x' * 30)
        for limit in (7, 10, 33):
            rows = e.layout(limit)
            for a, b in rows:
                self.assertLessEqual(width(e.text[a:b].rstrip()), limit)
            self.assertEqual(''.join(e.text[a:b] for a, b in rows), e.text.replace('\n', ''))
            e.at, seen = 0, [0]
            while e.vertical(1, limit):
                seen.append(e.row(e.layout(limit)))
            self.assertEqual(seen, list(range(len(rows))))


class View(unittest.TestCase):
    def item(self, kind, **more):
        return {'id': kind, 'type': kind, 'status': 'completed', 'startedAt': None,
                'completedAt': None, 'ordinal': 1, 'title': None, **more}

    def test_nothing_is_wider_than_the_screen(self):
        text = ('# Head **x**\n- item `code` ' + 'word ' * 40 + '\n> quote 日本語' * 9 +
                '\n```py\n' + 'x' * 200 + '\n```\n| a | ' + 'b' * 90 + ' |\n---')
        items = [self.item('assistant_message', text=text), self.item('user_message', text=text),
                 self.item('reasoning', text=text), self.item('todo_list', steps=[{'step': text}]),
                 self.item('command_execution', input=text, output=text),
                 self.item('file_change', fileName='f' * 99, diffStr='+a\n-' + 'b' * 99),
                 self.item('error', failure={'message': text}),
                 self.item('system_notice', message=text),
                 self.item('something_new', title='New', message=text)]
        for limit in (24, 80):
            for expanded in (False, True):
                for item in items:
                    rows = draw(item, limit, expanded)
                    self.assertTrue(rows, item['type'])
                    for row in rows:
                        self.assertLessEqual(width(row), limit, (item['type'], row))
                        self.assertNotIn('\n', row)

    def test_control_sequences_never_get_through(self):
        nasty = 'a\x1b]2;title\x07b\x1b[2Jc\x9bd\u202ee\rf\x1bPq\x1b\\g'
        self.assertNotRegex(clean(nasty), '[\x00-\x08\x0b-\x1f\x7f-\x9f\u202e]')
        for kind, key in (('assistant_message', 'text'), ('user_message', 'text'),
                          ('command_execution', 'output'), ('something_new', 'title')):
            for row in draw(self.item(kind, **{'input': '', key: nasty}), 80, True):
                self.assertNotRegex(re.sub(r'\x1b\[[0-9;]*m', '', row), '[\x00-\x1f\x7f-\x9f]')

    def test_markdown_keeps_what_was_said(self):
        plain = re.sub(r'\x1b\[[0-9;]*m', '', '\n'.join(markdown(
            'a * b * c and snake_case_name **bold** `x**y**`\n```\n  keep  this\n```', 80)))
        self.assertEqual(plain, 'a * b * c and snake_case_name bold x**y**\n    keep  this')

    def test_streaming_markdown_reuses_only_stable_lines(self):
        cache = {}
        for w, text in [(28, 'one\n```sh\n  ok'), (28, 'one\n```sh\n  ok\nnext'),
                        (28, 'one\n```sh\n  ok\nnext\n```\n**done**'),
                        (28, 'one\nreplacement'), (14, 'one\nreplacement')]:
            self.assertEqual(markdown(text, w, cache), markdown(text, w))

    TABLE = """| Check | State | Took | Notes |
|:---|:---:|---:|---|
| **unit** | pass | 12.8s | all 310 of them, run with `python3 -B tests/t3_ui_unit.py` on a quiet machine |
| 指輪 | | 3s | `a \\| b` and [notes](https://example.com/n) |"""

    def plain(self, text, limit, **how):
        return [ANSI.sub('', row).rstrip() for row in markdown(text, limit, **how)]

    def test_a_table_in_columns(self):
        self.assertEqual(self.plain(self.TABLE, 72), [
            '┌───────┬───────┬───────┬──────────────────────────────────────────────┐',
            '│ Check │ State │ Took  │                    Notes                     │',
            '├───────┼───────┼───────┼──────────────────────────────────────────────┤',
            '│ unit  │ pass  │ 12.8s │ all 310 of them, run with python3 -B         │',
            '│       │       │       │ tests/t3_ui_unit.py on a quiet machine       │',
            '├───────┼───────┼───────┼──────────────────────────────────────────────┤',
            '│ 指輪  │       │    3s │ a | b and notes                              │',
            '└───────┴───────┴───────┴──────────────────────────────────────────────┘'])
        head, unit = markdown(self.TABLE, 72)[1:4:2]
        self.assertIn(f'{BOLD}Check{RESET}', head)
        self.assertIn(f'{BOLD}unit{RESET}', unit)
        # In a list it stands under its item
        inside = '- so:\n' + '\n'.join('  ' + line for line in self.TABLE.split('\n'))
        self.assertEqual(self.plain(inside, 74)[1:], ['  ' + r for r in self.plain(self.TABLE, 72)])

    def test_a_table_with_no_room_for_columns(self):
        bar = '─' * 40
        self.assertEqual(self.plain(self.TABLE, 44), [
            bar, 'Check: unit', 'State: pass', 'Took: 12.8s',
            'Notes: all 310 of them, run with python3', '  -B tests/t3_ui_unit.py on a quiet machine',
            bar, 'Check: 指輪', 'State:', 'Took: 3s', 'Notes: a | b and notes', bar])
        for limit in range(12, 140):
            rows = markdown(self.TABLE, limit)
            self.assertLessEqual(max(map(width, rows)), limit)
            # Letters are how the place that is read survives a new width
            self.assertEqual(sum(map(letters, rows)), sum(map(letters, markdown(self.TABLE, 200))))

    def test_a_bar_alone_is_no_table(self):
        for text in ('a | b', 'ls | wc\n| sort', 'a | b\n---', '```\n| a |\n|---|\n```',
                     '| a | b |\n|---|', 'one | two\n\n|---|---|'):
            self.assertNotIn('┌', ''.join(self.plain(text, 60)), text)
            for word in re.findall(r'\w+', text):
                self.assertIn(word, ' '.join(self.plain(text, 60)))

    def test_a_table_with_rows_of_other_lengths(self):
        text = '| a | b |\n|---|---|\n| 1 |\n| `x | y` | 2 |\n| 1 | 2 | 3 | 4 |\nAfter'
        rows = self.plain(text, 60)
        self.assertRegex(rows[3], r'^│ 1 +│ +│$')
        self.assertRegex(rows[5], r'^│ x \| y │ 2 +│$')
        self.assertRegex(rows[7], r'^│ 1 +│ 2 \| 3 \| 4 │$')
        self.assertEqual(rows[-1], 'After')
        self.assertEqual(self.plain('| a | b |\n|---|---|\n| 1 | 2 |\n- c | d', 60)[-1], '• c | d')
        # Only a head yet, and no room for it
        head = '| ' + ' | '.join(f'title{i}' for i in range(9)) + ' |'
        for limit in (20, 34, 120):
            rows = ' '.join(self.plain(head + '\n|' + '---|' * 9, limit))
            for i in range(9):
                self.assertIn(f'title{i}', rows)

    def test_a_table_while_it_is_written(self):
        text, shown = f'Before.\n\n{self.TABLE}\n\nAfter | that', []
        for limit in (44, 72):
            cache = {}
            for end in range(1, len(text) + 1):
                rows = markdown(text[:end], limit, cache, writing=True)
                self.assertEqual(rows, markdown(text[:end], limit, writing=True))
                self.assertEqual(markdown(text[:end], limit, cache), markdown(text[:end], limit))
                plain = [ANSI.sub('', row).rstrip() for row in rows]
                if plain != shown:
                    shown = plain
                    # No half row, and nothing of the table as it was typed
                    self.assertNotRegex('\n'.join(plain), r'(?m)^\||:?---')
                    self.assertNotIn('12.8s │ all 310 of them, │', '\n'.join(plain))
            self.assertEqual(shown, self.plain(text, limit))
        # What was held back is there when no more of it comes
        self.assertIn('| Check | St', self.plain('| Check | St', 72))
        item = self.item('assistant_message', text='| Check | St', streaming=True, status='running')
        self.assertEqual(draw(item, 72, False), [])
        for over in (dict(streaming=False), dict(status='interrupted')):
            self.assertIn('Check', ''.join(draw({**item, **over}, 72, False)))

    def test_marks_in_a_line(self):
        for text, seen in (
                ('***both*** and _slanted_ and __two words__', 'both and slanted and two words'),
                ('**bold with `code` and [a](https://e.x) in it**', 'bold with code and a in it'),
                (r'a \*star\* and \_under\_ and \`tick\`', 'a *star* and _under_ and `tick`'),
                ('`` a ` tick `` and `` `x` ``', 'a ` tick and `x`'),
                ('[link with `code`](https://e.x/a_(b)) ![a picture](p.png "title")',
                 'link with code a picture'),
                ('<https://e.x/_a_/b>, https://e.x/_a_/b.', 'https://e.x/_a_/b, https://e.x/_a_/b.'),
                # None of these is a mark
                *((same, same) for same in (
                    'snake_case_name and __init__ and __main__.py', 'src/_a_/b and _test_.py',
                    '2*3*4 and *.py, *.js', 'src/*.py, tests/*.py', 'a/**/b.py and c/**/d.py', 'a < b > c', r'C:\Users\me and \d+',
                    'a ** b __ c * d _ e'))):
            self.assertEqual(self.plain(text, 200), [seen])
        self.assertEqual(self.plain('## Closed `one` ##', 60), ['Closed one'])
        self.assertEqual(self.plain('# In C#', 60), ['In C#'])

    def test_bold_goes_on_after_what_is_in_it(self):
        for base in ('', DIM):
            row = inline('**a `b` *c* d** e', base)
            at = {ch: row[:row.index(ch)].rpartition(RESET)[2] for ch in 'acde'}
            self.assertIn(BOLD, at['a'])
            self.assertIn(BOLD, at['c'])
            self.assertIn(ITALIC, at['c'])
            self.assertIn(BOLD, at['d'])
            self.assertNotIn(ITALIC, at['d'])
            self.assertNotIn(BOLD, at['e'])
            self.assertTrue(all(base in codes for codes in at.values()))

    def test_every_row_of_an_indented_line_is_indented(self):
        self.assertEqual(self.plain('- one\n\n  two three four five', 14),
                         ['• one', '', '  two three', '  four five'])
        for limit in (4, 5, 9, 12):
            for row in self.plain(' ' * 8 + 'two three four', limit):
                self.assertLessEqual(width(row), limit)

    def test_quotes(self):
        rows = self.plain('> one\n>\n> - two\n> > three\n>four\n\nfive', 60)
        self.assertEqual(rows, ['▎ one', '▎', '▎ • two', '▎ ▎ three', '▎ four', '', 'five'])
        self.assertEqual(self.plain('- so\n  > said', 60), ['• so', '  ▎ said'])
        for text in ('>' * 3000 + ' deep', '> ' * 3000 + 'deep'):
            for limit in (12, 80):
                rows = markdown(text, limit)
                self.assertLessEqual(max(map(width, rows)), limit)
                self.assertIn('deep', ''.join(self.plain(text, limit)))
        quoted = '\n'.join('> ' + line for line in self.TABLE.split('\n'))
        self.assertEqual(self.plain(quoted, 74), ['▎ ' + r for r in self.plain(self.TABLE, 72)])

    def test_wrap_and_fit(self):
        self.assertEqual([ANSI.sub('', r) for r in wrap('aa bb cc', 5)], ['aa bb', 'cc'])
        self.assertEqual([ANSI.sub('', r) for r in wrap('x' * 12, 5)], ['xxxxx', 'xxxxx', 'xx'])
        self.assertEqual(fit('日本語', 5), '日本…')

    def test_a_second_list_leaving_a_project_out(self):
        one, two, new = ({'id': i, 'title': i} for i in ('one', 'two', 'new'))
        s = Shell()

        def snapshot(projects, threads):
            s.apply({'kind': 'snapshot', 'snapshot': {'projects': projects, 'threads': threads}})
        snapshot([one, two], [{'id': 't'}])
        snapshot([{**one, 'title': 'changed'}], [])
        self.assertEqual([p['title'] for p in s.projects.values()], ['changed', 'two'])
        self.assertEqual(list(s.threads), ['t'])
        s.apply({'kind': 'project.removed', 'projectId': 'two'})
        self.assertEqual(list(s.projects), ['one'])
        # A whole one, as after a lost connection
        snapshot([new], [{'id': 't'}])
        self.assertEqual(list(s.projects), ['new'])

    def test_projects_alone_do_not_empty_the_list(self):
        s, thread = Shell(), {'id': 't', 'title': 'A b', 'projectId': 'p', 'updatedAt': 'x'}

        def snap(threads):
            return {'kind': 'snapshot', 'snapshot': {'projects': [], 'threads': threads}}
        s.apply(snap([thread]))
        s.apply(snap([]))
        self.assertEqual(s.find('a-B'), thread)
        s.apply({'kind': 'thread.updated', 'location': 'active', 'thread': {**thread, 'id': 'u'}})
        self.assertRaisesRegex(ValueError, 'names 2', s.find, 'a b')
        s.apply({'kind': 'thread.removed', 'location': 'active', 'threadId': 'u'})
        self.assertEqual(len(s.rows()), 1)

    def test_old_events_change_nothing(self):
        t = Thread('t')
        empty = {k: [] for k in ('runs', 'turnItems', 'runtimeRequests', 'messages',
                                 'providerThreads')}
        t.apply({'kind': 'snapshot', 'snapshotSequence': 5,
                 'projection': {'thread': {'id': 't', 'title': 'x'}, **empty}})
        run = {'id': 'r', 'ordinal': 1, 'status': 'running'}
        t.apply({'kind': 'event', 'sequence': 5, 'event': {'type': 'run.updated', 'payload': run}})
        self.assertEqual(t.state(), 'idle')
        t.apply({'kind': 'event', 'sequence': 6, 'event': {'type': 'run.updated', 'payload': run}})
        self.assertEqual(t.state(), 'working')


class Find(unittest.TestCase):
    def setUp(self):
        self.shell = Shell()
        self.ids = [f'thread:project:{n}:{end}' for n, end in
                    ((1, 'aa-6dd0f1'), (2, 'bb-77aa01'), (3, 'cc-77aa01'), (4, 'dd-123456'))]
        for tid, title in zip(self.ids, ('Gear search', 'Rings', 'Belts', '6dd0f1')):
            self.shell.threads[tid] = dict(id=tid, title=title, projectId='p')

    def one(self, want, n):
        self.assertEqual(self.shell.find(want)['id'], self.ids[n], want)

    def refused(self, want, *ns):
        with self.assertRaises(ValueError) as caught:
            self.shell.find(want)
        for n in ns:
            self.assertIn(self.ids[n], str(caught.exception))
        self.assertTrue(ns or 'no T3 thread' in str(caught.exception))

    def test_what_the_header_shows_can_be_typed(self):
        for want in ('Gear search', 'gear-search', '@gear-search', self.ids[0], 't3:' + self.ids[0]):
            self.one(want, 0)
        self.one('t3:123456', 3)

    def test_a_tail_is_six_or_more(self):
        self.one('aa-6dd0f1', 0)
        self.refused('d0f1')
        self.refused('t3:23456')
        self.refused('')

    def test_more_than_one_is_refused_with_full_ids(self):
        self.refused('77aa01', 1, 2)
        self.refused('t3:77aa01', 1, 2)
        # One thread's title is another's tail
        self.refused('6dd0f1', 0, 3)
        self.shell.threads[self.ids[1]]['title'] = 'gear  SEARCH'
        self.refused('@gear-search', 0, 1)
        self.one(self.ids[0], 0)

    def test_the_list_filters_by_what_it_shows(self):
        for words in ('t3:6dd0f1', '@gear-search', 'gear t3:6dd'):
            self.assertEqual([t['id'] for t in self.shell.rows(words)], [self.ids[0]], words)

    def test_idle_threads_stay_in_the_list_the_recent_first(self):
        s = Shell()
        s.apply({'kind': 'snapshot', 'snapshot': {'projects': [], 'threads': [
            {'id': str(n), 'title': f'n{n}', 'projectId': 'p',
             'updatedAt': f'2026-12-{n:02}T00:00:00Z'} for n in range(1, 25)]}})
        self.assertEqual([t['id'] for t in s.rows()], [str(n) for n in range(24, 0, -1)])
        self.assertEqual([t['id'] for t in s.rows('n3')], ['3'])

    def test_a_thread_that_comes_while_a_worker_reads_the_list(self):
        s = self.shell

        class Meanwhile(dict):
            def get(self, *a):
                s.threads.setdefault('new', dict(self, id='new'))
                return super().get(*a)
        s.threads[self.ids[0]] = Meanwhile(s.threads[self.ids[0]])
        self.assertEqual(sorted(t['id'] for t in s.rows()), sorted(self.ids))


class Provider(unittest.TestCase):
    def thread(self, *runs, active=None):
        t = Thread('t')
        t.thread['activeProviderThreadId'] = active
        t.providerThreads = {p: dict(id=p, driver=d, nativeThreadRef=dict(nativeId=p + '-sid'))
                             for p, d in (('a', 'claudeAgent'), ('b', 'codex'))}
        for n, (status, provider, *started) in enumerate(runs, 1):
            t.apply(dict(kind='event', sequence=n, event=dict(type='run.updated', payload=dict(
                id=n, ordinal=n, status=status, providerThreadId=provider,
                startedAt='2026-12-24T00:00:00Z' if started != [None] else None))))
        return t.sid(), t.provider().get('driver')

    def test_which_session_a_thread_is_in(self):
        a, b, none = ('a-sid', 'claudeAgent'), ('b-sid', 'codex'), (None, None)
        done = ('completed', 'a')
        for want, active, *runs in (
                (none, None),
                (a, 'a'),
                (a, None, ('starting', 'a', None)),
                (b, 'a', done, ('running', 'b')),
                (a, 'b', done, ('completed', 'b'), done),
                (a, 'a', done, ('queued', 'b', None)),
                (a, 'a', done, ('cancelled', 'b', None)),
                (b, 'a', done, ('interrupted', 'b')),
                (a, 'b', done, ('rolled_back', 'b')),
                (b, 'b', ('queued', 'a', None)),
                (a, None, done, ('failed', None)),
                # Its session is not known yet, and the last one is not it
                (none, 'a', done, ('preparing', 'new', None))):
            self.assertEqual(self.thread(*runs, active=active), want, (active, runs))


class Safety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for d in ('.claude/sessions', '.claude/fleet/hold', '.codex/fleet/transfers',
                  '.codex/fleet/live', '.claude/cache/context'):
            (self.home/d).mkdir(parents=True)

    def refused(self, **more):
        args = dict(sid=SID, driver='claudeAgent', state='completed', ran=time.time(),
                    home=self.home)
        try:
            t3_safety.check(**{**args, **more})
        except t3_safety.Refused as error:
            return error.kind

    def register(self, path, **more):
        (self.home/path).write_text(json.dumps({'sessionId': SID, 'pid': os.getpid(), **more}))

    def test_open_elsewhere(self):
        self.assertIsNone(self.refused())
        self.register('.claude/sessions/1.json', entrypoint='t3-code')
        self.assertIsNone(self.refused())
        self.register('.claude/sessions/2.json', entrypoint='cli')
        self.assertEqual(self.refused(allow_cold=True), 'held')
        self.register('.claude/sessions/2.json', entrypoint='cli', pid=2**22 + 5)
        (self.home/'.claude/sessions/3.json').write_text('{"half')
        self.assertIsNone(self.refused())
        self.register('.codex/fleet/live/7.json')
        self.assertEqual(self.refused(driver='codex'), 'held')

    def test_a_resume_that_has_not_registered_yet(self):
        rows = [['4242', 'pts/1', f'claude --x --resume {SID}']]
        real, t3_safety.processes = t3_safety.processes, lambda: rows
        self.addCleanup(setattr, t3_safety, 'processes', real)
        self.assertEqual(self.refused(), 'held')
        (self.home/'.claude/sessions/4242.json').write_text('{"sessionId": "another"}')
        self.assertIsNone(self.refused())
        (self.home/'.claude/sessions/4242.json').unlink()
        for tty, command in (('?', rows[0][2]), ('pts/1', f'vim resume {SID}')):
            rows[0][1:] = [tty, command]
            self.assertIsNone(self.refused())

    def test_holds_transfers_and_cold(self):
        old = time.time() - 4000
        self.assertEqual(self.refused(ran=old), 'cold')
        self.assertIsNone(self.refused(ran=old, allow_cold=True))
        self.assertIsNone(self.refused(ran=old, state='waiting'))
        self.assertIsNone(self.refused(ran=old, driver='codex'))
        (self.home/'.claude/cache/context'/SID).write_text(f'1\t2\t3\t{int(time.time()) + 60}\tx')
        self.assertIsNone(self.refused(ran=old))
        (self.home/'.codex/fleet/transfers'/SID).touch()
        self.assertEqual(self.refused(), 'transfer')
        (self.home/'.claude/fleet/hold'/SID).touch()
        self.assertEqual(self.refused(allow_cold=True), 'hold')


# wake_w of an App stays open: a thread that outlives its test still writes to it, and would
# write into whatever file got the number


class Composer(unittest.TestCase):
    def setUp(self):
        app = self.app = t3_ui.App(Mock())
        self.addCleanup(os.close, app.wake_r)
        app.thread, app.drafts, app.link = Mock(loaded=True, ended=False), Mock(), True
        app.thread.active.return_value = None
        app.thread.queued.return_value = []
        app.thread.runs = app.thread.turnItems = {}
        app.thread.thread = {}
        app.guard = Mock(return_value=Mock())
        app.editor.set('hello')

    def refused(self):
        self.app.submit()
        _, done = self.app.jobs.get_nowait()
        done(t3_safety.Refused('cold', 'expired'))
        self.app.client.command.assert_not_called()
        self.assertEqual(self.app.editor.text, 'hello')
        self.assertIn('Enter again', self.app.footer(80))

    def test_cold_confirmation_disappears_at_send(self):
        self.refused()
        later(self.app)
        self.app.submit()
        self.assertNotIn('Enter again', self.app.footer(80))
        self.assertIn('Sending', self.app.footer(80))
        run, done = self.app.jobs.get_nowait()
        done(run())
        self.app.client.command.assert_called_once()
        self.assertNotIn('Enter again', self.app.footer(80))
        self.assertNotIn('Sending', self.app.footer(80))

    def test_changed_draft_cannot_confirm(self):
        self.refused()
        self.app.editor.set('different')
        self.assertNotIn('Enter again', self.app.footer(80))
        self.app.submit()
        self.app.guard.assert_called_with(False)

    def test_late_cold_inspection_cannot_cover_a_reply(self):
        self.app.inspect()
        _, done = self.app.jobs.get_nowait()
        done(t3_safety.Refused('cold', 'expired'))
        self.assertNotIn('expired', self.app.footer(80))


def later(app):
    """A second press is taken for one that is meant only after a moment"""
    app.sure_at, app.last_press = 0, (None, 0)


class Sample(unittest.TestCase):
    def app(self, tid='claude'):
        from t3_demo import Demo
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = t3_ui.App(Demo(), demo_id(tid), mail=True)
        app.cache_root = tmp.name
        app.demo = app.link = True
        app.size = (35, 120)
        app.guard = lambda *a: lambda: None
        self.addCleanup(os.close, app.wake_r)
        self.addCleanup(app.leave)
        app.client.subscribe('shell', '', {})
        self.process(app)
        return app

    def process(self, app):
        while not app.events.empty():
            _, name, event = app.events.get()
            app.on_t3(name, event)

    def plain(self, app, h=35, w=120):
        app.size = (h, w)
        return [ANSI.sub('', row) for row in app.frame(h, w)]


class Ids(Sample):
    T3 = 't3:' + sample_id('claude')[-6:]
    SESSION = 'claude:' + sample_id('session/claude')[-6:]

    def head(self, app, w):
        row = self.plain(app, 35, w)[0]
        self.assertLessEqual(width(row), w)
        return row

    def test_what_goes_first_when_it_is_narrow(self):
        app = self.app()
        order = ['@gear-search', 'personal', '17%', 'Opus 5.6', 'MeioSim']
        for w, shown in ((30, 1), (40, 2), (54, 3), (66, 4), (80, 5), (120, 5)):
            row = self.head(app, w)
            self.assertEqual([x in row for x in order], [i < shown for i in range(5)], (w, row))
            self.assertIn('● idle', row)
            self.assertNotIn(self.T3, row)
            self.assertNotIn(self.SESSION, row)
        for w in range(12, 121):
            row = self.head(app, w)
            seen = [x in row for x in order]
            self.assertEqual(seen, sorted(seen, reverse=True), row)

    def test_the_account_and_when_it_is_not_the_folders(self):
        app = self.app()
        known, folder = app.accounts, app.folder('meio')
        for home, want in ((('work', 'work', ''), 'personal, not work'),
                           (('personal', 'work', str(int(time.time()) + 60)), 'personal till '),
                           (('personal', 'personal', ''), 'personal ')):
            known.folders = {folder: home}
            row = self.head(app, 120)
            self.assertIn('@gear-search  ' + ' ' * (want != 'personal ') + want, row)
            self.assertEqual(t3_ui.ODD in app.frame(35, 120)[0], want != 'personal ')
            self.assertIn('personal', self.head(app, 40))
        known.homes = dict(personal='/x')
        self.assertNotIn('personal', self.head(app, 120))
        known.names = {}
        self.assertNotIn('personal', self.head(app, 120))
        self.assertIn('  codex ', self.head(self.app('codex'), 40))

    def test_the_name_has_its_sessions_colour(self):
        from unittest.mock import patch
        app = self.app()
        app.demo = False
        app.jobs = queue.Queue()
        sid, blue, pink = app.thread.sid(), '\x1b[38;2;1;2;3m', '\x1b[38;2;4;5;6m'

        def name():
            return app.frame(35, 120)[0].split('@gear')[0]
        with patch.object(t3_ui, 'identity_colour', side_effect=[blue, pink, '']) as asked, \
                patch.object(t3_ui, 'pins', return_value=[1, 1]) as pins:
            def answer():
                run, done = app.jobs.get_nowait()
                done(run())
            self.assertIn(t3_ui.TEXT, name())
            self.assertEqual(asked.call_count, 0)
            answer()
            for _ in range(5):
                self.assertIn(blue, name())
            self.assertTrue(app.jobs.empty())
            pins.return_value = [1, 2]
            self.assertIn(blue, name())
            answer()
            self.assertIn(pink, name())
            asked.assert_called_with(sid)
            pins.return_value = [2, 2]
            name()
            answer()
            self.assertIn(t3_ui.TEXT, name())
            app.thread.providerThreads = {}
            self.assertIn(t3_ui.TEXT, name())
            self.assertTrue(app.jobs.empty())

    def test_a_mode_is_shown_only_when_it_is_not_full_access(self):
        app = self.app()
        self.assertNotIn('full-access', '\n'.join(self.plain(app)))
        app.thread.thread['runtimeMode'] = 'approval-required'
        self.assertIn('approval-required  ● idle', self.head(app, 120))

    def test_a_long_name_is_cut(self):
        app = self.app()
        app.thread.thread['title'] = 'A very long title about gear\nand rings'
        row = self.head(app, 40)
        self.assertNotIn('t3:', row)
        self.assertRegex(row, r'@a-very-long.*…  personal +● idle')
        self.assertIn('@a-very-long-title-about-gear-and-rings  personal', self.head(app, 80))

    def test_no_title_still_has_an_address(self):
        app = self.app()
        app.thread.thread['title'] = ''
        row = self.head(app, 60)
        self.assertIn(self.T3, row)
        self.assertNotIn('@', row)

    def test_no_session_yet(self):
        app = self.app()
        for provider in ({}, dict(id='p', driver='codex')):
            app.thread.providerThreads = {'p': provider}
            row = self.head(app, 120)
            self.assertNotRegex(row, 't3:|claude:|codex:|None')
            app.identify()
            panel = '\n'.join(self.plain(app))
            self.assertIn('Session ID\nno session yet', panel)
            self.assertNotIn('Provider', panel)
            app.identity = None

    def test_a_handoff_changes_the_session(self):
        app = self.app()
        app.identify()
        self.assertIn('Provider\nclaude\n', '\n'.join(self.plain(app)))
        new = dict(id='q', driver='codex', nativeThreadRef=dict(nativeId='019b-new-c0dec5'))
        for seq, (kind, payload) in enumerate((
                ('provider-thread.updated', new),
                ('run.updated', dict(id='later', ordinal=2, status='completed', requestedAt='',
                                     startedAt='x', providerThreadId='q'))), 1):
            app.on_t3('thread ' + app.thread.id, dict(kind='event', sequence=seq, event=dict(
                type=kind, payload=payload)))
        panel = '\n'.join(self.plain(app))
        self.assertIn('Provider\ncodex\nSession ID\n019b-new-c0dec5', panel)
        app.key('key', 'esc')

    def test_the_panel_can_be_copied(self):
        app = self.app()
        app.shell.projects['meio']['workspaceRoot'] = '/demo/A folder with  spaces/' + 'x' * 50
        app.identify()
        whole = [app.thread.id, sample_id('session/claude'), '@gear-search', self.T3,
                 app.shell.projects['meio']['workspaceRoot']]
        for w in (24, 40, 80):
            rows = self.plain(app, 40, w)
            for row in rows:
                self.assertEqual(row, row.rstrip())
                self.assertNotRegex(row, '[│─…]')
                self.assertLessEqual(width(row), w)
            for value in whole:
                self.assertIn(value, ''.join(rows))
        self.assertIn(app.thread.id, self.plain(app, 40, 100))

    def test_cut_loses_nothing(self):
        for text in ('a b  c ddd', '日本語 日本語', '/x y/' * 9):
            for limit in range(4, 12):
                rows = cut(text, limit)
                rows = [ANSI.sub('', row) for row in rows]
                self.assertEqual(''.join(rows), text)
                self.assertTrue(all(width(r) <= limit and r == r.rstrip() for r in rows), rows)

    def test_a_small_panel_scrolls(self):
        app = self.app()
        app.identify()
        self.assertNotIn('/demo/MeioSim', '\n'.join(self.plain(app, 8, 40)))
        for _ in range(9):
            app.key('key', 'pgdn')
            rows = self.plain(app, 8, 40)
        self.assertIn('Terminal', '\n'.join(rows))

    def test_two_threads_of_one_title(self):
        app = self.app()
        other = 't3:' + sample_id('second')[-6:]
        for width_ in (60, 120):
            app.picker = True
            text = '\n'.join(self.plain(app, 35, width_))
            self.assertIn(self.T3, text)
            self.assertIn(other, text)
        app.picker = False
        with self.assertRaisesRegex(ValueError, 'names 2'):
            app.shell.find('@gear-search')
        app.open(app.shell.find(other)['id'])
        self.process(app)
        self.assertEqual(app.thread.id, demo_id('second'))
        self.assertIn('@gear-search  codex', self.head(app, 120))

    def test_id_keeps_no_draft(self):
        app = self.app()
        app.editor.set('/id')
        app.submit()
        self.assertIsNotNone(app.identity)
        self.assertEqual(app.editor.text, '')


class Pointer(Sample):
    T3, SESSION = demo_id('claude'), sample_id('session/claude')

    def paint(self, app, h=35, w=120):
        from unittest.mock import patch
        self.sent = []
        with patch.object(t3_ui.os, 'get_terminal_size', return_value=(w, h)), \
                patch.object(t3_ui.sys, 'stdout'), \
                patch.object(t3_ui.os, 'write', side_effect=lambda fd, d: self.sent.append(d) or
                             len(d)):
            app.screen = []
            app.paint()
        self.assertNotIn(b'\x1b[900', b''.join(self.sent))
        return [ANSI.sub('', row) for row in app.screen]

    def click(self, app, x, y):
        app.pressed = None
        return self.mouse(app, ('press', (x, y)), ('release', (x, y)))

    def mouse(self, app, *moves):
        """What reached the clipboard"""
        import base64
        from unittest.mock import patch
        sent = []
        with patch.object(t3_ui.sys, 'stdout'), patch.object(
                t3_ui.os, 'write', side_effect=lambda fd, d: sent.append(d)):
            for kind, at in moves:
                app.key(kind, at)
        got = re.findall(rb'\x1b\]52;c;([^\x1b]*)\x1b\\', b''.join(sent))
        self.assertLessEqual(len(got), 1)
        return base64.b64decode(got[0]).decode() if got else None


class Click(Pointer):
    def check(self, app, rows, y, wanted):
        """Every cell of a row: `wanted` is [(text on screen, what it copies)] in order"""
        expected, at = [None] * 200, 0
        for text, value in wanted:
            start = rows[y].index(text, at)
            at = start + len(text)
            for x in range(width(rows[y][:start]), width(rows[y][:at])):
                expected[x] = value
        for x in range(width(rows[y]) + 2):
            self.assertEqual(self.click(app, x, y), expected[x], (x, rows[y]))

    def test_the_top_line_at_every_width(self):
        app = self.app()
        name, t3, session = (('@gear-search', 'gear-search'), ('t3:' + self.T3[-6:], self.T3),
                             ('claude:' + self.SESSION[-6:], self.SESSION))
        for w in (30, 40, 60, 80, 100, 120):
            rows = self.paint(app, 35, w)
            self.check(app, rows, 0, [name])
            self.assertNotIn(t3[0], rows[0])
            self.assertNotIn(session[0], rows[0])

    def test_wide_characters_and_a_cut_name(self):
        app = self.app()
        for title in ('日本語 の 指輪', '指輪' * 30):
            app.thread.thread['title'] = title
            full = title.replace(' ', '-')
            for w in (40, 60, 120):
                rows = self.paint(app, 35, w)
                shown = re.search(r'@\S+', rows[0])[0]
                self.check(app, rows, 0, [(shown, full)])

    def test_codex_and_the_note(self):
        app = self.app('codex')
        rows = self.paint(app)
        app.editor.set('a draft')
        self.assertTrue(self.click(app, rows[0].index('@review'), 0))
        self.assertIn('copied name', app.footer(80))
        self.assertIn('copied name', self.paint(app)[-1])
        app.copied = app.copied[0], time.time() - 1
        self.assertNotIn('copied', app.footer(80))
        self.assertEqual(app.editor.text, 'a draft')

    def test_each_row_of_the_panel(self):
        app = self.app()
        app.identify()
        for w in (40, 120):
            rows = self.paint(app, 40, w)
            values = {'Agent': 'gear-search', 'Message address': 't3:' + self.T3[-6:],
                      'T3 thread ID': self.T3, 'Provider': 'claude', 'Session ID': self.SESSION,
                      'Project': 'MeioSim', 'Folder': '/demo/MeioSim', 'Terminal': None}
            value = None
            for y, row in enumerate(rows):
                if row in values:
                    value = values[row]
                    self.assertIsNone(self.click(app, 0, y))
                elif row and y and not row.startswith(('Click', 'copied')):
                    self.assertEqual(self.click(app, 0, y), value, row)
                    self.assertIsNone(self.click(app, width(row), y))
            self.assertIsNotNone(app.identity)
        self.assertIn('copied folder', self.paint(app, 40, 120))

    def test_messages_and_the_thread_list(self):
        app = self.app()
        app.history = app.client.ledger(dict(id=self.T3))
        app.show_mail = True
        rows = self.paint(app)
        mac = app.history[0]['to']['id']
        y = next(i for i, r in enumerate(rows) if 'claude:' in r)
        self.check(app, rows, y, [('claude:' + mac[-6:], mac)])
        self.assertIn('copied claude id', self.paint(app)[0])
        app.show_mail = False
        for opened in ('c-p', 'c-x'):
            app.copied = '', 0
            app.key('key', opened)
            rows = self.paint(app, 35, 130)
            other = demo_id('second')
            short = 't3:' + other[-6:]
            y = next((i for i, r in enumerate(rows) if short in r), None)
            if opened == 'c-p' or y is not None:
                x = rows[y].index(short)
                self.assertEqual(self.click(app, x, y), other)
                self.assertIsNone(self.click(app, x - 1, y))
                self.assertIsNone(self.click(app, 5, y))
            self.assertEqual(app.thread.id, self.T3)
            app.key('key', 'esc')

    def test_what_lies_under_a_list_is_not_there(self):
        app = self.app()
        self.paint(app)
        app.key('key', 'c-p')
        self.paint(app)
        self.assertNotIn(0, app.hits)

    def test_a_click_never_answers_sends_or_moves(self):
        for state in ('plain', 'focus', 'typed', 'addressing', 'recipient', 'help', 'review'):
            app = self.app('permission' if state == 'focus' else 'claude')
            if state == 'focus':
                app.key('key', 'tab')
            if state in ('typed', 'recipient'):
                app.editor.set('words')
            if state == 'recipient':
                app.recipient = dict(name='x', target='t3:x', on='t3', mid='m', host=None)
            if state == 'addressing':
                app.key('text', '@')
            app.help = state == 'help'
            if state == 'review':
                app.changes()
            jobs = app.jobs.qsize(), app.mail_jobs.qsize()
            rows = self.paint(app)
            before = (app.editor.text, repr(app.focus), app.thread.id, app.recipient, app.help,
                      app.review, app.top, app.follow)
            for y in range(35):
                for x in range(0, 120, 7):
                    self.click(app, x, y)
            # A tool's row may have been opened. Closed, the talk stands where it did
            app.turned, app.cache = set(), {}
            self.paint(app)
            self.assertEqual((app.editor.text, repr(app.focus), app.thread.id, app.recipient,
                              app.help, app.review, app.top, app.follow), before, state)
            self.assertEqual((app.jobs.qsize(), app.mail_jobs.qsize()), jobs, state)
            self.assertTrue(rows)

    def test_the_wheel_still_scrolls(self):
        app = self.app()
        self.paint(app, 14, 80)
        app.key('wheel', -1)
        self.assertFalse(app.follow)
        app.identify()
        self.paint(app, 8, 60)
        app.key('wheel', 1)
        self.paint(app, 8, 60)
        self.assertEqual(app.id_scroll, 3)

    def test_the_panel_can_be_frozen_to_drag(self):
        app = self.app()
        app.identify()
        self.paint(app)
        self.assertTrue(app.mouse)
        app.key('key', 'm-c')
        rows = self.paint(app)
        self.assertFalse(app.mouse)
        self.assertIn(self.SESSION, rows)
        self.assertIsNone(self.click(app, 0, rows.index(self.SESSION)))
        app.key('key', 'esc')
        self.assertIsNotNone(app.identity)


class Selecting(Pointer):
    LONG = 'result = compute(alpha,  beta, "指輪の設定", [1, 2, 3])  # ' + 'keep  these  blanks ' * 4 + 'end'
    CODE = ['\tif ready:', '\t\t' + LONG, '', '    four  blanks\tand a tab']
    PROSE = 'A paragraph of words that has to wrap on both of the widths this is drawn at, ' \
        'and then goes on for some more of them'

    def show(self, app, *items, h=60, w=110):
        app.thread.turnItems = {
            f'i{n}': {'id': f'i{n}', 'ordinal': n, 'runId': 'run', 'status': 'completed', **item}
            for n, item in enumerate(items)}
        app.thread.timeline = None
        return self.paint(app, h, w)

    def spot(self, rows, words, last=False):
        """The cell of the first or the last character of some words"""
        y = next(y for y, row in enumerate(rows) if y and words in row)
        at = rows[y].index(words)
        return width(rows[y][:at + (len(words) if last else 1)]) - 1, y

    def drag(self, app, a, b):
        app.pressed = None
        got = self.mouse(app, ('press', a), ('drag', b), ('release', b))
        self.assertEqual(app.copied_note(),
                         f'copied {len(got)} character' + 's' * (len(got) != 1) if got else '')
        return got

    def everything(self, app):
        """Drag over all of the text"""
        rows = app.body['rows']
        return self.drag(app, (0, 1), (app.size[1] - 1, len(rows)))

    def both(self, *items, expanded=False):
        for w in (50, 110):
            app = self.app()
            app.expanded = expanded
            rows = self.show(app, *items, w=w)
            yield app, rows, w

    def message(self, text):
        return dict(type='assistant_message', text=text)

    def test_code_is_copied_as_it_was_written(self):
        code = '\n'.join(self.CODE)
        for fence in ('```py', '```'):
            for app, rows, w in self.both(self.message(f'Here:\n\n{fence}\n{code}\n```\n\nDone.')):
                self.assertEqual(self.everything(app), f'Here:\n\n{code}\n\nDone.')

    def test_a_tab_is_a_tab_wherever_it_is(self):
        code = '\tone\n\t\ttwo'
        for app, _, w in self.both(dict(type='user_message', text=code)):
            self.assertEqual(self.everything(app), code)
        for app, _, w in self.both(self.message('- a\n\t- b\tc')):
            self.assertEqual(self.everything(app), '- a\n\t- b\tc')

    def test_prose_joins_and_keeps_its_own_breaks(self):
        text = f'{self.PROSE}\nsecond  line\n\n{self.PROSE}'
        for app, rows, w in self.both(self.message(text)):
            self.assertEqual(self.everything(app), text)
        for app, rows, w in self.both(dict(type='user_message', text=text)):
            self.assertEqual(self.everything(app), text)

    def test_marks_that_are_not_seen_are_not_copied(self):
        text = '# Title\n\nSome **bold** and `code  here` and *slant*.\n\n> ' + self.PROSE
        want = f'Title\n\nSome bold and code  here and slant.\n\n{self.PROSE}'
        for app, rows, w in self.both(self.message(text)):
            self.assertEqual(self.everything(app), want)

    def test_a_nested_list(self):
        text = f'- first\n  - {self.PROSE}\n    - third\n* star\n1. one\n   2) two'
        for app, rows, w in self.both(self.message(text)):
            self.assertIn('•', '\n'.join(rows))
            self.assertEqual(self.everything(app), text)

    def test_a_table(self):
        text = '| name | value |\n|---|---|\n| 指輪 | 12 |\n| long | ' + 'word ' * 20 + '|'
        for app, rows, w in self.both(self.message(text)):
            self.assertEqual(self.everything(app), text)

    CHECKS = '| Check | Took | Notes |\n|---|--:|---|\n| unit | 12.8s | all 310 of them, run with ' \
        'python3 -B tests/t3_ui_unit.py on a quiet machine |\n| live | 3s | ls \\| wc |'

    def test_all_of_a_table_and_its_rows(self):
        for w in (40, 60, 110):
            app = self.app()
            rows = self.show(app, self.message(f'So:\n\n{self.CHECKS}\n\nDone.'), w=w)
            self.assertEqual(any('┌' in row for row in rows), w > 40)
            self.assertEqual(self.everything(app), f'So:\n\n{self.CHECKS}\n\nDone.')
            # Three clicks take the row, wherever they are in it
            at, app.pressed = self.spot(rows, 'quiet'), None
            got = [self.mouse(app, ('press', at), ('release', at)) for _ in range(3)]
            self.assertEqual(got, [None, 'quiet', self.CHECKS.split('\n')[2]])

    def test_inside_one_cell_of_a_table(self):
        note = self.CHECKS.split('\n')[2].split('|')[3].strip()
        for w in (40, 60, 110):
            app = self.app()
            rows = self.show(app, self.message(self.CHECKS), w=w)
            a, b = self.spot(rows, 'all 310'), self.spot(rows, 'machine', True)
            self.assertEqual(self.drag(app, a, b), note)
            self.assertEqual(self.drag(app, b, a), note, 'dragged upwards')
            # As far as the border, or over the name of the column, is still that cell
            self.assertEqual(self.drag(app, a, (w - 1, b[1])), note)
            self.assertEqual(self.drag(app, self.spot(rows, '12.8s'), self.spot(rows, '12.8s', True)),
                             '12.8s')
            # A bar is written as \\| only where it would end a cell
            self.assertEqual(self.drag(app, self.spot(rows, 'ls |'), self.spot(rows, '| wc', True)),
                             'ls | wc')
            self.assertEqual(self.drag(app, self.spot(rows, '12.8s'), b), f'12.8s | {note}')

    def test_only_that_cell_is_marked(self):
        app = self.app()
        rows = self.show(app, self.message(self.CHECKS), w=60)
        a, b = self.spot(rows, 'all 310'), self.spot(rows, 'machine', True)
        self.assertGreater(b[1], a[1])
        self.drag(app, a, b)
        self.show(app, self.message(self.CHECKS), w=60)
        marked = [re.findall(r'48;2;88;91;112m(.*?)\x1b\[49m', row) for row in app.screen[a[1]:b[1] + 1]]
        text = ' '.join(ANSI.sub('', part) for row in marked for part in row)
        self.assertNotRegex(text, 'unit |12.8s|│')
        self.assertIn('machine', text)

    COMMAND = "find . -name '*.py'  -print0 | xargs -0 grep -n 'a  b' " + '--include=x ' * 12 + '| head'

    def tool(self, command, output=''):
        return dict(type='command_execution', input=command, output=output,
                    startedAt='2026-12-24T00:00:00Z', completedAt='2026-12-24T00:00:09Z')

    def test_a_long_command_is_whole(self):
        for app, rows, w in self.both(self.tool(self.COMMAND)):
            self.assertIn('…', rows[1])
            self.assertEqual(self.everything(app), self.COMMAND)
            # Short of the cut, only what is under the mouse
            end = self.spot(rows, '*.py', True)
            self.assertEqual(self.drag(app, self.spot(rows, 'find'), end), "find . -name '*.py")

    def test_a_command_of_several_lines(self):
        command = 'cd x &&\n\tmake  all\n' + 'echo ' + 'y' * 150
        for expanded in (False, True):
            for app, rows, w in self.both(self.tool(command), expanded=expanded):
                self.assertEqual(self.everything(app), command)

    def test_output_under_a_command(self):
        output = 'a\tb\n  ' + 'path/' * 40 + 'end\nlast'
        for expanded in (False, True):
            for app, rows, w in self.both(self.tool('ls', output), expanded=expanded):
                self.assertEqual(self.everything(app), 'ls\n' + output if expanded else 'ls')

    def test_wide_characters_and_the_middle_of_lines(self):
        text = '最初の行 指輪の設定を変える\nplain middle line\n最後の行です、はい'
        for app, rows, w in self.both(self.message(text)):
            a, b = self.spot(rows, '指輪'), self.spot(rows, '行です', True)
            want = '指輪の設定を変える\nplain middle line\n最後の行です'
            self.assertEqual(self.drag(app, a, b), want)
            self.assertEqual(self.drag(app, b, a), want, 'dragged upwards')
            # Either half of a wide character is that character
            self.assertEqual(self.drag(app, a, (a[0] + 1, a[1])), '指輪')

    def test_over_several_messages(self):
        for app, rows, w in self.both(dict(type='user_message', text='ask me'),
                                      self.message('I answer'), self.tool('ls', 'out')):
            self.assertEqual(self.everything(app), 'ask me\n\nI answer\n\nls')

    def test_what_runs_in_the_background(self):
        app = self.app()
        t = app.thread
        for n in (0, 1, 2):
            jobs = [dict(kind='command', command='sleep 9', description='Run the\ntests'),
                    dict(kind='command', command='make all')][:n]
            t.providerThreads = {k: dict(p, pendingBackgroundTasks=jobs)
                                 for k, p in t.providerThreads.items()}
            rows = [ANSI.sub('', r) for r in app.below(60) if 'background' in ANSI.sub('', r)]
            self.assertEqual(rows, [[], ['◌ In the background: Run the tests'],
                                    ['◌ 2 in the background: Run the tests · make all']][n])
            self.assertTrue(all(width(r) <= 24 for r in app.background_rows(24)))
        app.expanded = True
        self.assertEqual(len(app.background_rows(60)), 2)

    def test_a_tool_is_one_line_once_it_is_done(self):
        def rows(expanded=False, **kw):
            item = dict(self.tool('ls -la | head', 'one\ntwo'), **kw)
            return [re.sub(r' \d+s$', '', ANSI.sub('', r).rstrip())
                    for r in draw(item, 80, expanded)]

        self.assertEqual(rows(status='completed'), ['● Bash ls -la | head'])
        self.assertEqual(rows(status='completed', outputOmitted=True), ['● Bash ls -la | head'])
        said = dict(description='List the files')
        self.assertEqual(rows(status='completed', **said), ['● Bash List the files  ls -la | head'])
        # Its own words alone would hide what runs, or what went wrong
        self.assertEqual(rows(status='failed', **said),
                         ['✗ Bash List the files', '  │ ls -la | head', '  │ one', '  │ two'])
        self.assertEqual(rows(status='running', **said),
                         ['◌ Bash List the files', '  │ ls -la | head', '  │ one', '  │ two'])
        self.assertEqual(rows(status='completed', description='ls -la | head'),
                         ['● Bash ls -la | head'])
        self.assertEqual(rows(True, status='completed', **said),
                         ['● Bash List the files', '  │ ls -la | head', '  │ one', '  │ two'])

    def test_tools_by_what_they_are_about(self):
        def row(tool, given):
            return ANSI.sub('', draw(dict(type='dynamic_tool', toolName=tool, input=given,
                                          status='completed'), 80, False)[0]).rstrip()
        self.assertEqual(row('Read', {'offset': 3, 'file_path': '/a/b.py'}), '● Read /a/b.py')
        self.assertEqual(row('mcp__t3-code__t3_thread_update', {'title': 'x'}),
                         '● t3-code - t3 thread update title: x')
        self.assertEqual(row('SendMessage', {'to': 'bob', 'summary': 's', 'message': 'hi'}),
                         '→ @bob')

    def test_a_long_description_leaves_room_for_the_command(self):
        for w in (30, 44, 80, 200):
            out, = draw(dict(self.tool('rm -rf ~/work'), description='tidy up ' * 40,
                             status='completed'), w, False)
            self.assertIn('…  rm -', ANSI.sub('', out))
            self.assertLessEqual(width(out), w)

    def plain(self, item, w=80, expanded=False):
        return [ANSI.sub('', r).rstrip() for r in draw(item, w, expanded)]

    def test_the_server_and_every_argument(self):
        def item(name, given, **kw):
            return dict(dict(type='dynamic_tool', toolName=name, input=given, status='completed',
                             title=name.split('__')[-1]), **kw)
        self.assertEqual(self.plain(item('mcp__prod-db__delete', {'path': '/c', 'recursive': True})),
                         ['● prod-db - delete path: /c, recursive: true'])
        request = {'body': 'x' * 300, 'method': 'DELETE', 'url': 'https://x/api'}
        row, = self.plain(item('mcp__http__request', request))
        self.assertTrue(row.startswith('● http - request method: DELETE, url: https://x/api, body: x'))
        whole = self.plain(item('mcp__http__request', request), expanded=True)
        for want in ('  │ method: DELETE', '  │ url: https://x/api'):
            self.assertIn(want, whole)
        self.assertEqual(''.join(whole[1:]).count('x'), 301)
        # Codex, and T3's own cut of a large one
        self.assertEqual(self.plain(item('http.request', {'method': 'DELETE'}, title='request',
                                         toolSource=dict(key='mcp:http', kind='integration'))),
                         ['● http - request method: DELETE'])
        self.assertEqual(self.plain(item('mcp__a__b', {'summary': '{"q":1…', 'truncated': True})),
                         ['● a - b {"q":1…'])
        read = item('Read', {'file_path': '/a/b', 'offset': 3}, title='Read /a/b')
        self.assertEqual(self.plain(read), ['● Read /a/b'])
        self.assertEqual(self.plain(read, expanded=True),
                         ['● Read /a/b', '  │ file_path: /a/b', '  │ offset: 3'])

    def test_a_message_that_did_not_arrive(self):
        from t3_view import result_tells
        def message(**kw):
            return dict(dict(type='dynamic_tool', toolName='SendMessage', status='completed',
                             input={'to': 'bob', 'message': 'hi'}), **kw)
        no = '{"success":false,"message":"No agent named bob"}'
        want = ['→ @bob not delivered', '  hi', '  │ No agent named bob']
        for told in (no, json.loads(no), [dict(type='text', text=no)]):
            self.assertEqual(self.plain(message(output=told)), want)
        for told in ('{"success":true,"message":"sent"}', 'plain', '', None, 7, []):
            self.assertEqual(self.plain(message(output=told)), ['→ @bob', '  hi'])
        lost = self.tool('wz send --receipt bob hi', 'no receipt from bob in 6s, check before resending')
        self.assertEqual(self.plain(lost), ['→ @bob not confirmed', '  hi',
                                            '  │ no receipt from bob in 6s, check before resending'])
        self.assertEqual(self.plain(self.tool('wz send bob hi', 'bob: given to T3 as a turn')),
                         ['→ @bob', '  hi'])
        # T3 leaves a finished tool's result out, so it is fetched for these alone
        self.assertTrue(result_tells(message(outputOmitted=True)))
        for other in (message(status='running'), lost, message(toolName='Read')):
            self.assertFalse(result_tells(other))
        # A message that is not text is no chat, and shows what it is
        self.assertIn('approve', self.plain(message(input={
            'to': 'bob', 'message': {'approve': True}}))[0])

    def test_a_diff(self):
        for w in (60, 120):
            app = self.app()
            app.changes()
            patch = ['@@ -1,2 +1,2 @@', ' \tkeep  this', '-\t' + self.LONG, '+\t\tnew']
            from t3_diff import files
            app.review.files = files([('', 'diff --git a/x b/x\n--- a/x\n+++ b/x\n' +
                                       '\n'.join(patch))])
            app.review.layout = None
            self.paint(app, 40, w)
            body = app.body
            self.assertEqual(body['view'], 'diff')
            got = self.drag(app, (body['x'], body['y']),
                            (w - 1, body['y'] + len(body['rows']) - 1))
            self.assertEqual(got, '\n'.join(patch))

    def test_the_messages_view_and_the_id_panel(self):
        for w in (50, 110):
            app = self.app()
            app.history = app.client.ledger(dict(id=self.T3))
            app.history[0]['text'] = f'\tcode\n{self.PROSE}'
            app.history, app.inbox = app.history[:1], []
            app.show_mail = True
            rows = self.paint(app, 40, w)
            start = next(i for i, r in enumerate(rows) if r.strip() == 'code')
            end = next(i for i, r in enumerate(rows) if r.endswith('more of them'))
            self.assertEqual(self.drag(app, (0, start), (w - 1, end)), f'\tcode\n{self.PROSE}')
            app.show_mail = False
            app.identify()
            rows = self.paint(app, 60, 40)
            y = rows.index(ANSI.sub('', cut(self.T3, 40)[0]))
            app.pressed = None
            n = len(cut(self.T3, 40))
            self.assertEqual(self.drag(app, (0, y), (39, y + n - 1)), self.T3)

    def clicks(self, app, at, n):
        app.pressed = None
        for _ in range(n):
            got = self.mouse(app, ('press', at), ('release', at))
        return got

    def test_two_clicks_a_word_and_three_a_line(self):
        path = 'src/' + 'deep/' * 12 + 'gear.zig'
        text = f'Look at {path}, then stop\nnext line'
        for app, rows, w in self.both(self.message(text)):
            at = self.spot(rows, 'src/')
            self.assertIsNone(self.clicks(app, at, 1))
            self.assertEqual(self.clicks(app, at, 2), path)
            self.assertEqual(self.clicks(app, at, 3), f'Look at {path}, then stop')

    def test_the_block_covers_what_is_not_text(self):
        grey = '\x1b[48;2;1;2;3m'
        for row, want in (('', '      '), ('a\x1b[0m b', 'a b   '), (f'{grey}ab\x1b[0m', 'ab    ')):
            out = invert(row, 0, 6)
            self.assertEqual(ANSI.sub('', out), want)
            self.assertTrue(out.replace(grey, '').startswith(CHOSEN), repr(out))
            self.assertEqual(out[-5:], '\x1b[49m')
        self.assertTrue(invert(f'{grey}abcd', 1, 3).endswith(grey + 'd'))

    def test_what_is_selected_is_one_solid_block(self):
        app = self.app()
        rows = self.show(app, self.message('one two three\nfour'))
        self.drag(app, self.spot(rows, 'two'), self.spot(rows, 'two', True))
        self.paint(app, 60, 110)
        solid = re.compile(re.escape(CHOSEN) + r'(.*?)\x1b\[4[89]')
        found = solid.findall('\n'.join(app.screen))
        self.assertEqual([ANSI.sub('', f) for f in found], ['two'])
        app.key('text', 'x')
        self.paint(app, 60, 110)
        self.assertNotIn(CHOSEN, ''.join(app.screen))
        self.assertEqual(app.editor.text, 'x')
        self.drag(app, self.spot(rows, 'two'), self.spot(rows, 'two', True))
        self.assertIsNone(self.click(app, 40, 1))
        self.assertIsNone(app.sel)

    def test_it_stays_on_its_words_while_output_streams(self):
        app = self.app()
        lines = [f'line number {n}' for n in range(40)]
        rows = self.show(app, self.message('\n'.join(lines)), h=20)
        want, app.pressed = rows[3].strip(), None
        a, b = self.spot(rows, want), self.spot(rows, want, True)
        self.mouse(app, ('press', a), ('drag', b))
        for n in range(40, 50):
            lines.append(f'line number {n}')
            now = self.show(app, self.message('\n'.join(lines)), h=20)
        self.assertEqual(now[3].strip(), want, 'the view moved under the mouse')
        self.assertEqual(self.mouse(app, ('release', b)), want)
        rows = self.paint(app, 20, 110)
        self.assertTrue(app.follow)
        self.assertIn('line number 49', '\n'.join(rows))

    def test_held_below_the_text_it_scrolls(self):
        app = self.app()
        lines = [f'line number {n}' for n in range(60)]
        self.show(app, self.message('\n'.join(lines)), h=20)
        app.scroll(-1000)
        rows = self.paint(app, 20, 110)
        app.pressed = None
        self.mouse(app, ('press', self.spot(rows, 'line number 0')), ('drag', (109, 19)))
        for n in range(200):
            app.pull(time.monotonic() + n)
            self.paint(app, 20, 110)
        self.assertEqual(self.mouse(app, ('release', (109, 19))), '\n'.join(lines))

    def test_nothing_is_copied_that_was_not_selected(self):
        app = self.app()
        rows = self.show(app, self.message('one'))
        self.assertIsNone(self.drag(app, (60, 1), (70, 1)))
        self.assertIsNone(self.drag(app, (0, len(rows) - 4), (90, len(rows) - 4)))
        self.assertIsNone(self.mouse(app, ('release', (3, 1)), ('drag', (9, 1))))

    def test_the_parts_of_the_app_share_no_name(self):
        parts = [{n for n in vars(c) if not n.startswith('__')} for c in t3_ui.App.__mro__[:-1]]
        self.assertEqual(sum(map(len, parts)), len(set().union(*parts)))
        self.assertFalse((set(vars(self.app())) - {'guard'}) & set().union(*parts))

    def test_the_kept_sources_are_bounded(self):
        from unittest.mock import patch
        import t3_view
        with patch.object(t3_view, 'KEEP', t3_view.keep.size + 5000):
            for n in range(50):
                t3_view.keep(f'{n}' * 500)
            self.assertLessEqual(t3_view.keep.size, t3_view.KEEP)
        self.assertEqual((t3_view.KEPT[0], t3_view.KEPT[1]), ('', '\t'))
        self.assertEqual(len(t3_view.KEPT), len(t3_view.NUMBERS))


class OpenRow(Pointer):
    """A click on one row does for it what ctrl-o does for all"""
    show, spot, clicks = Selecting.show, Selecting.spot, Selecting.clicks
    message, both = Selecting.message, Selecting.both

    def ran(self, command, lines=3, **more):
        return dict(type='command_execution', input=command,
                    output='\n'.join(f'{command} says {n}' for n in range(lines)), **more)

    def seen(self, app, *words):
        rows = '\n'.join(self.paint(app, app.size[0], app.size[1]))
        return [w in rows for w in words]

    def test_it_opens_and_closes_only_that_row(self):
        for app, rows, w in self.both(self.ran('one'), self.ran('two'), self.message('Done.')):
            for want in (True, False, True):
                self.assertIsNone(self.click(app, *self.spot(rows, 'Bash one')))
                self.assertEqual(self.seen(app, 'one says 2', 'two says'), [want, False])
            app.key('key', 'c-o')
            self.assertEqual(self.seen(app, 'one says 2', 'two says 2'), [True, True])
            self.click(app, *self.spot(self.paint(app, 60, w), 'Bash two'))
            self.assertEqual(self.seen(app, 'one says 2', 'two says'), [True, False])
            app.key('key', 'c-o')
            self.assertEqual(self.seen(app, 'one says', 'two says'), [False, False])

    def test_whatever_is_cut_short(self):
        long = '\n\n'.join(f'part {n}' for n in range(20))
        for item, at in ((self.ran('make', 30, status='failed', exitCode=2), 'more lines'),
                         (dict(type='reasoning', text='First this\n\npart 19'), 'First this'),
                         (dict(type='user_message', text=f'[from anna] {long}'), 'more line'),
                         (dict(type='file_change', fileName='a.py', diffStr='+part 19'), 'a.py'),
                         (dict(type='dynamic_tool', toolName='Read', input=dict(path='/x'),
                               output='part 19'), 'Read'),
                         (dict(type='shell', state='done', command='ls', mid='', code='0', secs=1,
                               output='\n'.join(f'part {n}' for n in range(99))), 'more lines')):
            app = self.app()
            rows = self.show(app, item)
            want = 'make says 19' if 'exitCode' in item else 'part 19'
            self.assertNotIn(want, '\n'.join(rows))
            self.click(app, *self.spot(rows, at))
            self.assertEqual(self.seen(app, want), [True], item['type'])

    def test_the_output_is_fetched_once_and_only_for_it(self):
        app, asked = self.app(), []
        whole = {f'i{n}': dict(self.ran(name), id=f'i{n}', status='completed')
                 for n, name in enumerate(('one', 'two'))}
        app.client.call = lambda tag, given: asked.append((tag, given['itemId'])) or dict(
            item=whole[given['itemId']])
        rows = self.show(app, *(dict(self.ran(x), output=None, outputOmitted=True)
                                for x in ('one', 'two')))
        at = self.spot(rows, 'Bash two')
        self.click(app, *at)
        self.seen(app)
        self.assertTrue(app.jobs.qsize())
        while not app.jobs.empty():
            run, done = app.jobs.get()
            done(run())
        self.assertEqual(self.seen(app, 'one says', 'two says 2'), [False, True])
        self.assertTrue(app.follow)
        for _ in range(2):
            self.click(app, *at)
            self.seen(app)
        self.assertEqual((asked, app.jobs.qsize()), ([('orchestration.getTurnItem', 'i1')], 0))

    def talk(self, lines=40, **more):
        app = self.app()
        rows = self.show(app, *(self.message(f'word {n}') for n in range(30)),
                         self.ran('one now', lines, **more), self.message('Done.'), h=30)
        self.assertTrue(app.follow)
        return app, rows, self.spot(rows, 'Bash one')

    def test_it_stays_under_the_pointer_and_the_end_is_followed_again(self):
        for lines in (2, 40):
            app, before, at = self.talk(lines)
            self.click(app, *at)
            rows = self.paint(app, 30, 110)
            self.assertEqual(rows[:at[1] + 1], before[:at[1] + 1])
            self.assertEqual(rows[at[1] + 1].strip(), '│ one now says 0')
            self.assertFalse(app.follow)
            self.click(app, *at)
            self.assertEqual(self.paint(app, 30, 110), before)
            self.assertTrue(app.follow)

    def test_in_a_short_talk_it_does_not_jump_when_the_output_comes(self):
        app = self.app()
        rows = self.show(app, self.ran('one', 0, outputOmitted=True), h=30)
        app.client.call = lambda tag, given: dict(item=dict(
            self.ran('one', 90), id='i0', status='completed'))
        at = self.spot(rows, 'Bash one')
        self.click(app, *at)
        self.paint(app, 30, 110)
        while not app.jobs.empty():
            run, done = app.jobs.get()
            done(run())
        rows = self.paint(app, 30, 110)
        self.assertIn('one says 0', '\n'.join(rows))
        self.assertEqual(self.spot(rows, 'Bash one'), at)

    def test_two_clicks_still_take_a_word(self):
        for opened in (False, True, 'end'):
            app, before, at = self.talk(9)
            if opened:
                self.click(app, *at)
                before = self.paint(app, 30, 110)
            if opened == 'end':  # closing it moves all of the talk
                app.key('key', 'end')
                before = self.paint(app, 30, 110)
            was = app.turned, app.top, app.follow
            at = self.spot(before, 'one now', True)
            app.pressed = None
            for n, want in ((1, None), (2, 'now'), (3, 'one now')):
                self.assertEqual(self.mouse(app, ('press', at), ('release', at)), want)
                rows = self.paint(app, 30, 110)
                # Not the last one, which says what was copied
                self.assertEqual(rows[:-1] == before[:-1], n > 1, (opened, n))
            self.assertEqual((app.turned, app.top, app.follow), was)

    def test_two_clicks_open_no_link_that_the_first_brought(self):
        app = self.app()
        link = '\n\n'.join(['https://a.invalid/' + 'x' * 40] * 20)
        rows = self.show(app, dict(type='user_message', text=f'[from anna] {link}'), h=30)
        at = self.spot(rows, 'more lines')
        self.assertIsNone(app.hit(*at))
        app.pressed = None
        with patch.object(app, 'browse') as browse:
            for hit in None, 'link', None:
                self.assertEqual((app.hit(*at) or (0, 0, None))[2], hit)
                self.mouse(app, ('press', at), ('release', at))
                self.paint(app, 30, 110)
            browse.assert_not_called()

    def test_a_message_to_an_agent_opens_as_the_command_it_is(self):
        app = self.app()
        rows = self.show(app, self.ran("wz send anna 'y'", 1), self.ran('one'), h=30)
        y = next(y for y, row in enumerate(rows) if row.startswith('→ @anna'))
        self.assertEqual([r.strip() for r in rows[y + 1:y + 4]], ['y', '', '● Bash one'])
        self.click(app, 60, y)
        self.assertEqual([r.strip() for r in self.paint(app, 30, 110)[y:y + 3]], [
            "● Bash wz send anna 'y'", "│ wz send anna 'y' says 0", '● Bash one'])

    def test_what_does_not_turn_it(self):
        app, before, at = self.talk(5)
        self.click(app, *self.spot(before, 'word 29'))
        self.assertEqual((app.turned, app.follow), (set(), True))
        self.click(app, *at)
        rows = self.paint(app, 30, 110)
        blank = next(y for y, row in enumerate(rows) if y and not row.strip())
        for spot in (self.spot(rows, 'now says 0'), self.spot(rows, 'word 29'), (3, blank)):
            self.click(app, *spot)
            self.assertEqual(self.paint(app, 30, 110), rows)
        # A drag, and one that ends somewhere else
        end = at[0] + 6, at[1]
        self.assertEqual(self.mouse(app, ('press', at), ('drag', end), ('release', end)), 'on')
        app.key('key', 'esc')
        self.assertEqual(self.paint(app, 30, 110)[:-1], rows[:-1])
        # Below the talk, the blank row under a message, and beside a subagent's name
        app = self.app()
        text = '\n\n'.join(f'part {n}' for n in range(20))
        rows = self.show(app, dict(type='user_message', text=f'[from anna] {text}'), dict(
            type='subagent', title='mill', childThreadId='t', prompt='Do it', result='Did it'),
            self.ran('one'), h=30)
        end = self.spot(rows, 'Bash one')[1]
        for spot in ((5, end + 3), (5, self.spot(rows, 'more line')[1] + 1),
                     (100, self.spot(rows, 'Agent mill')[1])):
            self.click(app, *spot)
            self.assertEqual(app.turned, set(), spot)

    def test_another_thread_opens_with_all_closed(self):
        app, _, at = self.talk()
        self.click(app, *at)
        self.assertTrue(app.turned)
        app.open(demo_id('codex'))
        self.assertFalse(app.turned)


class Talk(Pointer):
    """Agents' messages, as they were in two real threads but for the names"""
    show, spot, drag = Selecting.show, Selecting.spot, Selecting.drag
    everything, both, message = Selecting.everything, Selecting.both, Selecting.message
    DIR = '/tmp/claude-1000/s/773220116694/scratchpad/try'
    JOB = f"""Two parts, one worker each. Part 1: write {DIR}/one.txt with the 10 largest files \
in /home/jmu/personal/wezterm/fleet, name and size. Part 2: write {DIR}/two.txt with the number \
of lines of each file. Tell me when both are checked."""
    SHORT = 'Part 1: write one.txt with the 10 largest files in …/fleet, name'

    def heard(self, text, **more):
        return dict(type='user_message', text=text, **more)

    def ran(self, command, status='completed', **more):
        return dict(type='command_execution', input=command, **{**more, 'status': status})

    def body(self, rows):
        return [r.rstrip() for r in rows[1:next(i for i, r in enumerate(rows) if i > 1 and
                                                r.startswith('───'))]
                if r.strip() and 'Folder changed' not in r]

    def test_what_came_in(self):
        app = self.app()
        for text, want in (
                ('[from anna-w2] finished: Done. The line counts are in `%s/two.txt`.' % self.DIR,
                 ['← @anna-w2 finished', '  Done. The line counts are in two.txt.']),
                ('[from anna-w1] finished: Done. The list is in [%s/one.txt](%s/one.txt).' % (
                    self.DIR, self.DIR),
                 ['← @anna-w1 finished', '  Done. The list is in one.txt.']),
                ('[from anna] finished', ['← @anna finished']),
                ('[from anna] finished with a question: Which?',
                 ['← @anna finished with a question', '  Which?']),
                ('[from anna] finished early, so what now?',
                 ['← @anna', '  finished early, so what now?']),
                ('[from anna] [from ben] hello', ['← @anna', '  [from ben] hello']),
                ('[from a T3 agent] hello', ['← a T3 agent', '  hello']),
                ('[from anna@mac] - one\n- two', ['← @anna@mac', '  • one', '  • two']),
                ('[from anna] hi\n\n(Another agent, claude, sent this, not the user. To answer: '
                 'x reply 1 TEXT)', ['← @anna', '  hi'])):
            self.assertEqual(self.body(self.show(app, self.heard(text))), want)
        rows = self.show(app, self.heard(f'[from anna] [from anna] {self.JOB}'))
        self.assertEqual(self.body(rows)[0], '← @anna')
        self.assertIn(self.SHORT, ' '.join(r.strip() for r in rows))
        self.assertNotIn('[from', '\n'.join(rows))
        self.assertEqual(self.body(self.show(app, self.heard('Look', createdBy='system'))),
                         ['← T3', '  Look'])

    JOINED = '[from anna-w1] finished: All good.\n\nTwo files.\n\n[from ben] Is it live?\n\n' \
        '[from ben] And [from anna] too'

    def test_each_part_of_a_joined_message_has_its_sender(self):
        app = self.app()
        want = ['← @anna-w1 finished', '  All good.', '  Two files.', '← @ben', '  Is it live?',
                '← @ben', '  And [from anna] too']
        for mid in ('wz-1', 'done-1'):
            item = self.heard(self.JOINED, messageId=mid)
            self.assertEqual(self.body(self.show(app, item)), want)
            for copy, rows, w in self.both(item, expanded=True):
                self.assertEqual(self.everything(copy), self.JOINED)
        # Nothing is joined to one with another id, so what it quotes is its own
        rows = self.body(self.show(app, self.heard(self.JOINED, messageId='one-1')))
        self.assertEqual([r for r in rows if '←' in r], ['← @anna-w1 finished'])

    def test_each_part_of_a_joined_message_that_waits(self):
        app = self.app()
        app.thread.runs['q'] = dict(id='q', ordinal=99, status='queued', queuePosition=0,
                                    userMessageId='wz-1')
        app.thread.messages['wz-1'] = dict(id='wz-1', text=self.JOINED, createdBy='agent')
        for app.expanded in (False, True):
            app.thread.timeline = None
            rows = [r for r in self.plain(app, 40, 100) if '←' in r]
            for row, sender in zip(rows[-3:], ('@anna-w1 finished', '@ben', '@ben')):
                self.assertTrue(row.startswith(f'← {sender} · queued'), row)

    def test_jacobs_own_stay_as_they_are(self):
        app = self.app()
        for text in ('hello [from anna] there', '[from anna]no space', '[fromage] x',
                     f'see {self.DIR}/one.txt'):
            self.assertEqual(self.body(self.show(app, self.heard(text)))[0], '❯ ' + text)

    def test_a_copy_is_the_text_as_it_came(self):
        for text in (f'[from anna] [from anna] {self.JOB}', '[from anna] finished: Done.\nAll of it',
                     '[from a T3 agent] hello', '[from anna] finished', '[from anna] one\n\n  two'):
            for app, rows, w in self.both(self.heard(text), expanded=True):
                self.assertEqual(self.everything(app), text)

    def test_a_click_copies_the_name_or_the_whole_path(self):
        link = '[the docs](https://example.invalid/a_b) and [`x.py`](/a/x.py)'
        for app, rows, w in self.both(self.heard(f'[from anna-w1] finished: {self.JOB} {link}'),
                                      expanded=True):
            for words, want in (('@anna', 'anna-w1'), ('one.txt', self.DIR + '/one.txt'),
                                ('…/fleet', '/home/jmu/personal/wezterm/fleet'),
                                ('docs', 'https://example.invalid/a_b'), ('x.py', '/a/x.py')):
                self.assertEqual(self.click(app, *self.spot(rows, words)), want)
            self.assertIsNone(self.click(app, *self.spot(rows, 'worker')))
            self.assertIsNone(self.click(app, *self.spot(rows, 'finished')))

    def test_a_click_on_a_link_opens_it_where_he_sits(self):
        said = 'Up at http://127.0.0.1:8127/. Or `http://b.invalid/x`, [here](https://c.invalid/d)'
        for app, rows, w in self.both(self.message(said)):
            jobs = []
            app.apart = lambda run, done=None: jobs.append((run, done))
            with patch.object(t3_select, 'browser', return_value='/b/brave'), \
                    patch.object(t3_select.subprocess, 'Popen') as ran:
                ran.return_value.wait.return_value = 0
                for words, want in (('127.0', 'http://127.0.0.1:8127/'),
                                    ('b.inv', 'http://b.invalid/x'),
                                    ('here', 'https://c.invalid/d')):
                    app.browsed = 0
                    for _ in range(2):  # a double click is one
                        self.assertIsNone(self.click(app, *self.spot(rows, words)))
                    self.assertEqual((len(jobs), app.notice), (1, f'Opening {want}'))
                    run, done = jobs.pop()
                    run()
                    self.assertEqual(ran.call_args[0][0], ['/b/brave', want])
            with patch.object(app, 'copy') as copy:
                done(None)
                copy.assert_not_called()
                done(OSError('gone'))
            self.assertEqual(copy.call_args[0][0], 'https://c.invalid/d')

    def test_a_browser_that_stays_is_left_alone_and_one_that_fails_is_told_of(self):
        app = self.app()
        with tempfile.TemporaryDirectory() as folder, patch.object(t3_select, 'WAITS', .5), \
                patch.object(app, 'copy') as copy:
            brave, pid = Path(folder)/'brave', Path(folder)/'pid'
            for script, told in (f'echo $$ > {pid}; exec sleep 30', 0), ('exit 1', 1):
                brave.write_text('#!/bin/sh\n' + script)
                brave.chmod(0o755)
                with patch.object(t3_select, 'browser', return_value=str(brave)), \
                        patch.object(app, 'apart', lambda run, done: done(self.outcome(run))):
                    app.browse('https://a.invalid/', 'https://a.invalid/')
                self.assertEqual(copy.call_count, told)
            os.kill(int(pid.read_text()), signal.SIGKILL)  # raises had it been ended

    @staticmethod
    def outcome(run):
        try:
            return run()
        except Exception as error:
            return error

    def test_a_link_that_moves_under_the_pointer_is_not_opened(self):
        app, rows, w = next(iter(self.both(self.message('see https://a.invalid/x'))))
        x, y = self.spot(rows, 'a.inv')[:2]
        with patch.object(app, 'browse') as browse:
            link = app.hit(x, y)
            for before, opened in (None, 0), ((*link[:3], 'https://b.invalid/'), 0), (link, 1):
                app.browsed = 0
                with patch.object(app, 'hit', side_effect=lambda *_: before):
                    app.pointer('press', x, y)
                app.pointer('release', x, y)
                self.assertEqual(browse.call_count, opened)
                app.pressed = None

    def test_which_browser(self):
        with patch.object(t3_select.shutil, 'which', side_effect=lambda n, path: '/x/' + n):
            self.assertIsNone(t3_select.browser())  # over ssh, as all tests
            with patch.dict(os.environ):
                del os.environ['SSH_CONNECTION']
                for system, want in (('darwin', '/x/open'), ('linux', '/x/brave')):
                    with patch.object(t3_select.sys, 'platform', system):
                        self.assertEqual(t3_select.browser(), want)

    def test_what_ends_the_sentence_is_not_of_the_address(self):
        for text, rest in (('http://a.invalid/.', '.'), ('http://a.invalid/x?', '?'),
                           ('http://a.invalid', ''), ('http://a.invalid/a_(b)', ''),
                           ('http://a.invalid/a_(b)).', ').'), ('http://a.invalid/x,', ','),
                           ('http://a.invalid/?q=1&r=[2]', '')):
            self.assertEqual(t3_view.address(text), (text[:len(text) - len(rest)], rest))

    def written(self, app):
        """[(address, the words the terminal has under it)] of all that was put on the screen"""
        got, lines = [], app.screen
        with patch.object(t3_ui.sys, 'stdout'), patch.object(
                t3_ui.os, 'write', side_effect=lambda fd, d: got.append(d) or len(d)):
            app.screen = []
            app.write(lines)
        out = []
        for row in re.split(r'\x1b\[\d+;1H', b''.join(got).decode()):
            parts = re.split(r'\x1b\]8;([^\x1b]*)\x1b\\', row)
            self.assertNotIn('\x1b[90', ''.join(parts[::2]))
            out += [(to.split(';', 1)[1], ANSI.sub('', words).rstrip())
                    for to, words in zip(parts[1::2], parts[2::2]) if to != ';']
            self.assertEqual(parts[-2] if len(parts) > 1 else ';', ';', 'closed in its row')
        return out

    def test_the_terminal_gets_the_whole_address(self):
        long = 'https://example.invalid/' + 'way/' * 30 + 'end'
        for app, rows, w in self.both(self.message(
                f'[the docs](https://example.invalid/a_b) or <{long}>, or http://x.invalid/c.')):
            got = self.written(app)
            self.assertEqual(got[0], ('https://example.invalid/a_b', 'the docs'))
            parts = [words for to, words in got if to == long]
            self.assertGreater(len(parts), 1)
            self.assertEqual(''.join(parts), long)
            self.assertIn('http://x.invalid/c', got[-1][0])
            self.assertEqual(self.click(app, *self.spot(rows, 'way/')), long)
            app.loading = app.screen[1:-4]  # shown again while another thread loads
            for row in app.loading:
                self.assertNotIn('\x1b]', row)
                self.assertLessEqual(width(clip(row, 30)), 30)
            cut = [clip(row, 5) + 'x' for row in app.loading if '\x1b[9010' in row]
            self.assertTrue(cut)
            self.assertTrue(all(t3_select.linking(row).endswith(
                '\x1b]8;;\x1b\\x\x1b]8;;\x1b\\') for row in cut), 'nothing after it is one')

    def test_no_other_link_than_a_web_address(self):
        app = self.app()
        self.show(app, self.message('[a](file:///etc/passwd) [b](nvim:///x:1) [c](/a/x.py) '
                                    '[d](javascript:alert) [e](https://) [f](ssh://x)'))
        self.assertEqual(self.written(app), [])
        for given, want in (('https://a.b/\x1b]52;c;x\x07y', 'https://a.b/]52;c;xy'),
                            ('https://a.b/ä?q=1&r=%20#x', 'https://a.b/%C3%A4?q=1&r=%20#x'),
                            ('HTTP://a.b\n/c\x9b', 'HTTP://a.b/c'), ('xhttps://a.b', ''),
                            ('', ''), (None, '')):
            self.assertEqual(t3_select.web(given), want)

    def test_a_reply_shows_links_by_their_label_and_other_paths_whole(self):
        path = self.DIR + '/one.txt'
        app = self.app()
        rows = self.show(app, self.message(f'- [one.txt]({path}): **big**\n- [{path}]({path})\n'
                                           f'- `{path}` and {path}'))
        self.assertEqual(self.body(rows), ['● • one.txt: big', '  • one.txt', f'  • {path} and',
                                           f'    {path}'])

    def test_long_ones_are_cut(self):
        text = '\n'.join(f'line {n}' for n in range(20))
        for item, first in ((self.heard('[from anna] ' + text), '← @anna'),
                            (self.ran(f"wz send anna '{text}'"), '→ @anna')):
            app = self.app()
            self.assertEqual(self.body(self.show(app, item)),
                             [first, *(f'  line {n}' for n in range(6)), '  … 14 more lines, ctrl-o'])
        app = self.app()
        app.expanded = True
        self.assertIn('  line 19', self.show(app, self.heard('[from anna] ' + text)))

    def test_what_was_sent(self):
        import shlex
        app = self.app()
        want = ['→ @anna', '  Look at $5 and "that"']
        text = 'Look at $5 and "that"'
        for command in (f"wz send anna '{text}'", 'wz send anna "Look at \\$5 and \\"that\\""',
                        f"wz send --receipt --timeout 9 anna '{text}'",
                        f"~/.claude/bin/wz send --force -- anna '{text}' 2>&1",
                        f"{Path.home()}/.local/bin/wz send anna '{text}'",
                        f"cc-mail send t3:anna --force '{text}'",
                        f"cc-mail send --id x anna '{text}'",
                        f"wz send anna '[from me] {text}'", f"wz send \\\n  anna '{text}'",
                        f'wz send anna "$(cat <<\'EOF\'\n{text}\nEOF\n)"'):
            shell = '/usr/bin/zsh -lc ' + shlex.quote(command)
            for given in (command, shell):
                self.assertEqual(self.body(self.show(app, self.ran(given))), want, given)
        self.assertEqual(self.body(self.show(app, self.ran("wz send 467 'x'"))), ['→ pane 467', '  x'])
        self.assertIn('→ @anna sending…', self.show(app, self.ran("wz send anna 'x'", 'running')))

    def test_anything_less_sure_stays_bash(self):
        app = self.app()
        for command in ("cd x && wz send anna 'y'", "wz send anna 'y'; echo rc=$?",
                        "wz send anna 'y'\necho more", 'wz send anna "$TEXT"', 'wz send anna "`id`"',
                        'wz send anna "$(cat file)"', 'wz send anna "$(cat <<EOF\n$x\nEOF\n)"',
                        "wz send anna 'y' | tail -1", "wz send anna 'y' > log", 'wz send anna *',
                        "wz send --paste anna 'y'", "wz send --help", "wz send . 'y'", 'wz send anna',
                        "cc-mail send anna -", "cc-mail reply 123 'y'", "echo wz send anna 'y'",
                        "wz send anna 'y", "wz send anna {a,b}", "X=1 wz send anna 'y'",
                        "wz send anna 'y' &", "wz read anna", "wz send anna y # why",
                        "/tmp/evil/wz send anna 'y'", "./wz send anna 'y'", "bin/wz send anna 'y'",
                        "/tmp/.claude/bin/wz send anna 'y'", "~/x/wz send anna 'y'",
                        "'~/.claude/bin/wz' send anna 'y'", "/tmp/cc-mail send anna 'y'",
                        "/tmp/evil/bash -c \"wz send anna 'y'\""):
            rows = self.body(self.show(app, self.ran(command)))
            self.assertTrue(rows[0].startswith('● Bash '), (command, rows))

    def test_ctrl_o_shows_the_command(self):
        app = self.app()
        app.expanded = True
        rows = self.body(self.show(app, self.ran("wz send anna 'y'", output='given to T3')))
        self.assertEqual(rows, ["● Bash wz send anna 'y'", '  │ given to T3'])

    def test_a_failed_one_says_why(self):
        app = self.app()
        app.whole = lambda item: dict(item, output='wz: refused: anna is cold')
        for more in (dict(output='wz: refused: anna is cold'), dict(outputOmitted=True)):
            rows = self.show(app, self.ran("wz send anna 'y'", 'failed', **more))
            app.cache = {}
            self.assertEqual(self.body(self.paint(app)),
                             ['→ @anna failed', '  y', '  │ wz: refused: anna is cold'])
        self.assertIn(t3_ui.RED, app.lines(app.thread.items(), 0, 100)[0])

    def test_codex_shows_only_the_command(self):
        app = self.app()
        for given, want in (("/usr/bin/zsh -lc 'git status --short'", 'git status --short'),
                            ('/usr/bin/zsh -lc "echo \\$HOME \'a\'"', "echo $HOME 'a'"),
                            ("bash -c 'a' b c", "bash -c 'a' b c"),
                            ('zsh -lc "$X"', 'zsh -lc "$X"'), ('zsh -lc ls', 'ls')):
            self.assertEqual(self.body(self.show(app, self.ran(given))), ['● Bash ' + want])

    def test_what_was_not_read_is_not_shown_as_read(self):
        app = self.app()
        run = app.thread.runs['run']
        for of_run, given, shown in (
                (dict(status='interrupted'), dict(status='cancelled', inputIntent='steer'),
                 'Not answered'),
                (dict(status='interrupted'), dict(status='completed', inputIntent='steer'), None),
                (dict(status='running'), dict(status='cancelled', inputIntent='steer'), None),
                (dict(status='interrupted', startedAt=None), dict(inputIntent='queued_turn'),
                 'Not read'),
                (dict(status='interrupted'), dict(inputIntent='queued_turn'), None)):
            run.update(startedAt='2026-12-24T05:00:00Z', userMessageId='m')
            run.update(of_run)
            for text in ('do it', '[from anna] do it'):
                rows = '\n'.join(self.show(app, dict(type='user_message', text=text, messageId='m',
                                                     **given)))
                self.assertIn('do it', rows)
                got = re.search(r'⎿  (.*): the turn was stopped first', rows)
                self.assertEqual(got and got[1], shown, (of_run, given, text))

    def test_queued_ones(self):
        app = self.app()
        run = dict(next(iter(app.thread.runs.values())), id='q', status='queued', userMessageId='m')
        app.thread.runs = {'q': run}
        app.thread.messages['m'] = dict(text='[from anna-w2] finished: Done. All of it')
        text = '\n'.join(self.plain(app))
        self.assertIn('← @anna-w2 finished · queued', text)
        self.assertIn('Done. All of it', text)
        app.thread.messages['m'] = dict(createdBy='agent', text='Look here\nsecond line')
        app.editor.set('still typing')
        text = '\n'.join(self.plain(app))
        self.assertIn('an agent · queued', text)
        self.assertIn('Look here second line', text)
        self.assertIn('ctrl-p threads', text)
        app.shell.threads['thread:test'] = dict(title='night-review')
        app.thread.messages['m']['senderThreadId'] = 'thread:test'
        self.assertIn('night-review · queued Look here', '\n'.join(self.plain(app)))
        app.editor.set('/he')
        self.assertIn('Look here second line', '\n'.join(self.plain(app)))
        app.editor.set('draft')
        run['queueHeld'] = True
        app.thread.messages['m']['text'] = 'Long report ' * 20 + 'last word'
        text = '\n'.join(self.plain(app, w=60))
        self.assertIn('held', text)
        self.assertIn('Long report', text)
        self.assertIn('ctrl-o', text.lower())
        app.expanded = True
        self.assertIn('last word', '\n'.join(self.plain(app, w=60)))
        self.assertEqual(app.editor.text, 'draft')
        app.expanded = False
        run['queueHeld'] = False
        app.editor.set('')
        app.thread.messages['m'] = dict(text='mine')
        self.assertIn('❯ mine', '\n'.join(self.plain(app)))

    def test_each_name_in_its_colour(self):
        from unittest.mock import patch
        app = self.app()
        app.demo, app.jobs = False, queue.Queue()
        tint = {'anna': '\x1b[38;2;1;2;3m', 'ben': '\x1b[38;2;4;5;6m', 'gone': ''}
        with patch.object(t3_ui, 'named_colour', side_effect=lambda n: tint[n]) as asked, \
                patch.object(t3_ui, 'identity_colour', return_value=''), \
                patch.object(t3_ui, 'pins', return_value=[1]) as pins:
            def answers():
                while not app.jobs.empty():
                    self.assertLessEqual(app.jobs.qsize(), 2)
                    run, done = app.jobs.get()
                    done(run())
            items = [self.heard('[from anna] a'), self.ran("wz send ben 'b'"),
                     self.heard('[from gone] c'), self.heard('[from anna] d')]
            self.show(app, *items)
            answers()
            app.follow_pins()
            row = lambda i: app.lines(app.thread.items(), i, 100)[1 if i == 2 else 0]
            for i, name in enumerate(('anna', 'ben')):
                self.assertIn(tint[name], app.lines(app.thread.items(), i, 100)[0])
            self.assertIn(t3_ui.TEXT, app.lines(app.thread.items(), 2, 100)[0])
            self.assertEqual(asked.call_count, 3)
            tint['anna'] = '\x1b[38;2;7;8;9m'
            pins.return_value = [2]
            app.follow_pins()
            answers()
            self.assertIn(tint['anna'], app.lines(app.thread.items(), 3, 100)[0])

    def test_no_width_is_too_small(self):
        name = 'a-very-long-name-' * 4
        items = [self.heard(f'[from {name}] finished: {self.JOB}'),
                 self.ran(f"wz send {name} '{self.JOB}'", 'failed', output='no ' * 40),
                 self.message(f'[{self.DIR}/{"x" * 50}.txt]({self.DIR}/y)')]
        for w in (8, 12, 20, 34, 60):
            app = self.app()
            for row in self.show(app, *items, w=w):
                self.assertLessEqual(width(row), w)
            for item in app.thread.items():
                for row in t3_ui.draw(item, w, False):
                    self.assertLessEqual(width(row), max(w, 6), (w, row))


class InTalk(Pointer):
    """/find, and alt-up and alt-down"""

    def app(self, n=60, expanded=False, **more):
        app = super().app()
        items = app.thread.turnItems
        items.clear()
        app.thread.runs.clear()
        app.thread.timeline = None
        for i in range(n):
            text = more.get(f'x{i}') or f'Line {i} of **the** talk'
            items[f'i{i}'] = dict(id=f'i{i}', ordinal=i, status='completed', text=text, type=(
                'user_message' if i % 20 == 5 else 'assistant_message'))
        app.follow, app.top = True, (0, 0)
        self.paint(app)
        return app

    def type(self, app, *keys):
        for key in keys:
            kind = 'key' if key in ('enter', 'esc', 'up', 'down', 'm-up', 'm-down', 'backspace', 'c-c',
                                    'pgup', 'c-o', 'tab', 'end', 'home', 'c-u') else 'text'
            app.key(kind, key)
            self.paint(app)
            while app.seek and app.seek_more(1):
                pass
        rows = self.paint(app)
        # Marked, by what a terminal does with it
        self.marked = [m for row in app.screen for m in re.findall('\x1b\\[7m(.*?)\x1b\\[27m', row)]
        return rows

    def shown(self, rows, text):
        return any(text in row for row in rows[1:-4])

    def test_spans(self):
        rows = draw(dict(id='a', type='assistant_message', status='completed', text=(
            'A **bold** word that `wraps` over the end\n\n```py\nabcdefghijklmnopqrstuvwxyz0123456789\n```'
            '\n\n| one | two |\n|---|---|\n| red fox runs far | blue |')), 24, False)
        plain = [ANSI.sub('', r) for r in rows]
        for words in ('BOLD  word', 'word that wraps over', 'wxyz0123', 'the end abc', 'fox runs'):
            found = t3_seek.spans(rows, words)
            self.assertEqual(len(found), 1, (words, plain))
            got = ''.join(plain[n][a:b] for n, a, b in found[0])
            self.assertEqual(re.sub(r'[\s│]', '', got).lower(), re.sub(r'\s', '', words).lower())
        self.assertEqual(t3_seek.spans(rows, 'red blue'), [])
        self.assertEqual(t3_seek.spans(rows, ' '), [])
        wide = t3_seek.spans(['日本語 text'], '本語')
        self.assertEqual(wide, [[(0, 2, 6)]])

    def test_find_as_it_is_typed_and_back(self):
        app = self.app(x10='the needle', x30='a Needle and a needle', x58='nee')
        before = self.paint(app)
        app.editor.set('/find')
        rows = self.type(app, 'enter')
        self.assertIn('Find', rows[-3])
        rows = self.type(app, 'nee')
        self.assertEqual((self.marked, app.seek['at']), (['nee'], ('i58', 0)))
        rows = self.type(app, 'dle')
        self.assertEqual((app.seek['at'], self.marked), (('i30', 1), ['needle']))
        self.assertTrue(self.shown(rows, 'a Needle and a needle'))
        self.assertIn('3 of 3', rows[-3])
        self.type(app, 'up', 'up')
        self.assertEqual(app.seek['at'], ('i10', 0))
        self.type(app, 'up')
        self.assertEqual((app.seek['at'], app.notice), (('i30', 1), 'From the end again'))
        rows = self.type(app, 'esc')
        self.assertIsNone(app.seek)
        self.assertEqual((rows[1:-4], app.follow, app.editor.text), (before[1:-4], True, ''))
        self.assertEqual(self.marked, [])
        # What was typed there is not gone
        app.editor.set('/find')
        self.type(app, 'enter', 'up')
        self.assertEqual(app.seek['editor'].text, 'needle')

    def test_one_in_sight_moves_nothing(self):
        app = self.app()
        before = self.paint(app)
        app.editor.set('/find line 55')
        rows = self.type(app, 'enter')
        self.assertEqual((rows[1:-4], self.marked), (before[1:-4], ['Line 55']))
        rows = self.type(app, 'backspace', '6', 'enter')
        self.assertEqual((rows[1:-4], self.marked), (before[1:-4], ['Line 56']))
        # What the agent writes meanwhile does not push it away
        app.thread.turnItems['z'] = dict(id='z', ordinal=99, type='assistant_message',
                                         status='completed', text='new\n\n' * 30)
        self.assertEqual(self.type(app)[1:-4], before[1:-4])

    def test_none_above_is_looked_for_below(self):
        app = self.app(x50='needle', x55='needle')
        self.type(app, 'home')
        app.editor.set('/find needle')
        self.type(app, 'enter')
        self.assertEqual(app.seek['at'], ('i50', 0))

    def test_nothing_found_stays_to_be_changed(self):
        app = self.app()
        app.editor.set('/find nowhere')
        rows = self.type(app, 'enter', 'enter')
        self.assertTrue(app.seek['bar'])
        self.assertIn('nothing found', rows[-3])
        self.assertTrue(app.follow)

    def test_the_draft_and_the_words_after_are_kept(self):
        app = self.app(x30='needle', x31='needle')
        app.submit = Mock()
        app.editor.set('half a draft ')
        rows = self.type(app, 'm-up', '/', 'needle?', 'backspace', 'enter')
        self.assertIn('2 of 2', rows[-1])
        self.assertIn('half a draft', rows[-3])
        self.assertIsNone(app.cursor)
        self.type(app, 'enter', 'tab', 'N')
        self.assertEqual((app.seek['at'], app.editor.text), (('i30', 0), 'half a draft '))
        app.submit.assert_not_called()
        app.seek['run_at'] -= 1
        # The first letters of a word were taken for keys
        self.type(app, 'n', 'n', 'ow')
        self.assertIsNone(app.seek)
        self.assertEqual(app.editor.text, 'half a draft nnow')
        self.type(app, 'm-up', '{')
        app.seek['run_at'] -= 1
        self.type(app, 'x')
        self.assertEqual(app.editor.text, 'half a draft nnowx')
        self.type(app, 'm-up')
        app.key('paste', 'nN\n/')
        self.assertEqual((app.seek, app.editor.text), (None, 'half a draft nnowxnN\n/'))
        # Without words to find, n is only a letter
        self.type(app, 'm-up', 'n')
        self.assertEqual((app.seek, app.editor.text), (None, 'half a draft nnowxnN\n/n'))

    def test_a_message_of_more_lines_is_no_search(self):
        app = self.app()
        text = '/find the bug in this:\n\n  def f()'
        app.editor.set(text)
        with patch.object(app, 'put_in') as sent:
            self.type(app, 'enter')
        self.assertIsNone(app.seek)
        self.assertEqual((sent.call_args[0][0], app.editor.text), (text, text))

    def test_a_word_after_a_slow_n(self):
        app = self.app(x30='needle')
        app.editor.set('/find needle')
        self.type(app, 'enter', 'enter')
        with patch.object(app, 'next_found', side_effect=lambda _: time.sleep(t3_seek.TYPING + .1)):
            self.type(app, 'n', 'o')
        self.assertEqual(app.editor.text, 'no')

    def test_no_restart_during_a_search(self):
        app = self.app()
        app.demo, app.client.link_up = False, Mock()
        app.new_ready = app.restart_asked = True
        self.type(app, 'm-up')
        app.update(time.monotonic())
        self.assertFalse(app.restarting)
        self.type(app, '/', 'foo')
        app.update(time.monotonic())
        self.assertFalse(app.restarting)
        self.type(app, 'esc', 'esc')
        app.update(time.monotonic())
        self.assertTrue(app.restarting)

    def test_own_messages(self):
        app = self.app(70, x25='[from anna] not mine')
        tops = []
        for key in ('m-up', 'm-up', '{', '{'):
            rows = self.type(app, key)
            tops.append(rows[1].strip(' ❯')[:7])
        self.assertEqual(tops, ['Line 45', 'Line 5 ', 'Line 5 ', 'Line 5 '])
        self.assertEqual(app.notice, 'Your first message here')
        self.assertTrue(self.type(app, '}')[1].strip(' ❯').startswith('Line 45'))
        self.type(app, 'm-down', 'm-down')
        self.assertTrue(app.follow)
        self.type(app, 'esc')
        self.type(app, 'm-down')
        self.assertIsNone(app.seek)
        rows = self.type(app, 'm-up', 'c-c')
        self.assertTrue(rows[1].strip(' ❯').startswith('Line 45'))
        self.assertTrue(app.running and not app.leave_until)

    def test_a_click_in_the_box_is_for_typing(self):
        app = self.app()
        app.editor.set('a draft')
        rows = self.type(app, 'm-up')
        self.click(app, 4, next(y for y, row in enumerate(rows) if 'a draft' in row))
        self.type(app, 'n')
        self.assertEqual((app.seek, app.editor.text), (None, 'a ndraft'))

    def test_one_near_the_end_and_back_from_it(self):
        app = self.app(47)
        self.type(app, 'm-up')
        self.type(app, 'm-up')
        first = app.top
        self.assertEqual(first[0], 'i5')
        for _ in range(3):
            self.type(app, 'm-down')
        self.assertTrue(app.follow)

    def test_nothing_sent_yet(self):
        app = self.app(4)
        self.type(app, 'm-up')
        self.assertEqual((app.seek, app.notice), (None, 'Nothing was sent here yet'))

    def test_no_letter_answers_a_question(self):
        app = self.app(x30='needle')
        app.attend, ask = Mock(), dict(id='r')
        app.focus = dict(id='r', sent=False)
        with patch.object(app, 'focus_key') as answers, patch.object(app, 'question', return_value=[]):
            for key in ('m-up', 'enter', 'n', '1'):
                app.key('text' if len(key) == 1 else 'key', key)
        answers.assert_not_called()
        self.assertEqual((app.focus, app.waved, app.editor.text), (None, 'r', 'n1'))
        app.begin_seek('')
        self.assertFalse(app.may_attend())

    def test_letters_of_the_line_do_nothing_else(self):
        app = self.app()
        app.editor.set('/find')
        self.type(app, 'enter', '?', '@', '!', '/')
        self.assertEqual((app.seek['editor'].text, app.help, app.editor.text), ('?@!/', False, ''))

    def test_vim(self):
        app = self.app(x30='needle')
        app.editor = t3_vim.Vim('a draft', 3)
        text, mode = app.editor.text, app.editor.mode
        self.type(app, 'm-up', '/', 'needle', 'enter', 'n', 'esc')
        self.assertEqual((app.editor.text, app.editor.mode, app.seek), (text, mode, None))

    def test_output_is_not_fetched_to_be_searched(self):
        app = self.app()
        for i in range(20):
            app.thread.turnItems[f'i{i}'].update(type='command_execution', input=f'run {i}',
                                                 outputOmitted=True)
        self.type(app, 'c-o')
        with patch.object(app, 'do') as asks:
            app.editor.set('/find run 3')
            self.type(app, 'enter')
            self.assertEqual(app.seek['at'], ('i3', 0))
            wanted = asks.call_count
        self.assertLess(wanted, 20)
        self.assertGreater(wanted, 0)  # those on the screen

    def test_a_long_talk_is_searched_bit_by_bit(self):
        app = self.app(4000, x3='needle')
        app.begin_seek('needle')
        longest, turns = 0, 0
        while app.seek['at'] is None and turns < 4000:
            start = time.monotonic()
            app.mind_seek()
            longest, turns = max(longest, time.monotonic() - start), turns + 1
        self.assertEqual(app.seek['at'], ('i3', 0))
        self.assertGreater(turns, 3)
        # The next one without waiting, though not all was looked at
        app = self.app(4000, x3990='needle', x3989='needle')
        app.begin_seek('needle')
        app.seek_more(0)
        for _ in range(12):
            app.seek_more(0)
        self.assertEqual(app.seek['at'], ('i3990', 0))
        app.seek['bar'] = False
        app.key('text', 'N')
        self.assertEqual(app.seek['at'], ('i3989', 0))
        self.assertTrue(app.seek['todo'])

    def test_a_resize_and_a_turned_row_keep_the_place(self):
        app = self.app(x30='needle ' * 3)
        app.editor.set('/find needle')
        self.type(app, 'enter', 'up', 'enter')
        self.assertEqual(app.seek['at'], ('i30', 1))
        self.paint(app, 30, 60)
        while app.seek_more(1):
            pass
        self.assertIn('2 of 3', self.paint(app, 30, 60)[-1])
        self.type(app, 'c-o')
        self.assertEqual(app.seek['at'], ('i30', 1))


class Folded(Pointer):
    """A long paste is one line, and never less than itself anywhere else"""
    LOG = '\n'.join(f'{n}: a line of some log' for n in range(80))
    LABEL = '[Pasted text #1 +79 lines]'

    def setUp(self):
        t3_paste.KNOWN.clear()

    def box(self, rows):
        return ' '.join(' '.join(rows[-5:-1]).split())

    def test_one_line_and_sent_whole(self):
        app = self.app()
        app.put_in = Mock()
        app.key('text', 'look: ')
        app.key('paste', self.LOG)
        app.key('text', ' ok?')
        rows = self.paint(app)
        self.assertIn(f'❯ look: {self.LABEL} ok?', self.box(rows))
        whole = f'look: {self.LOG} ok?'
        self.assertEqual(app.editor.text, whole)
        app.key('key', 'enter')
        app.put_in.assert_called_once_with(whole, False)

    def test_short_ones_and_other_boxes_are_as_they_were(self):
        for text, folds in (('a\nb\nc', False), ('a\nb\nc\n', False), ('a\nb\nc\nd', True),
                            ('x' * 800, False), ('x' * 801, True)):
            e = t3_vim.editor()
            e.take('paste', text, None)
            self.assertEqual((e.raw != text, e.text), (folds, text))
            e = Editor()
            e.take('paste', text, None)
            self.assertEqual((e.raw, e.text), (text, text))

    def test_kept_by_all_that_moves_a_draft(self):
        app = self.app()
        self.paint(app)
        whole = f'see {self.LOG}\nplease'
        app.key('text', 'see ')
        app.key('paste', self.LOG)
        app.key('key', 'c-j')
        app.key('text', 'please')

        def there():
            self.assertEqual(app.editor.text, whole)
            self.assertIn(self.LABEL, self.box(self.paint(app)))
        there()
        app.key('key', 'c-s')
        self.assertEqual((app.editor.text, app.stash), ('', whole))
        app.key('key', 'c-s')
        there()
        app.key('key', 'c-c')
        self.assertEqual(app.editor.text, '')
        app.key('key', 'up')
        there()
        app.key('key', 'c-c')
        app.key('key', 'c-y')
        there()
        app.key('key', 'left')
        app.save()
        # Another window, which knows nothing but what is on the disk
        for known in t3_paste.KNOWN, t3_paste.FOLDS, t3_paste.WHOLE:
            known.clear()
        t3_paste.BOOK[1] = None
        app.drafts.close()
        app.put_up(app.thread, app.kept(app.thread.id))
        there()
        self.assertEqual(app.editor.place, len(whole) - 1)
        # Without that file it is drawn in full, and still there
        for known in t3_paste.KNOWN, t3_paste.FOLDS, t3_paste.WHOLE:
            known.clear()
        app.editor.set(whole)
        self.assertEqual((app.editor.text, app.editor.raw), (whole, whole))

    def test_opened_by_a_click_or_the_same_paste(self):
        app = self.app()
        app.key('text', 'see ')
        app.key('paste', self.LOG)
        rows = self.paint(app)
        self.assertIn('paste again', rows[-1])
        app.key('paste', self.LOG)
        self.assertEqual((app.editor.raw, app.editor.at), ('see ' + self.LOG,) + (4 + len(self.LOG),))
        app.key('key', 'c-_')
        self.assertEqual(len(app.editor.raw), 5)
        rows = self.paint(app)
        y = next(y for y, row in enumerate(rows) if self.LABEL in row)
        self.click(app, 2, y)
        self.assertEqual((len(app.editor.raw), app.editor.at), (5, 0))
        self.click(app, 70, y)
        self.assertEqual((len(app.editor.raw), app.editor.at), (5, 5))
        self.click(app, 12, y)
        self.assertEqual(app.editor.raw, 'see ' + self.LOG)
        # Changed there it is his own text
        app.key('key', 'end')
        app.key('text', '!')
        self.assertEqual(app.editor.text, app.editor.raw)
        app.editor.set(app.editor.text)
        self.assertIn('some log!', app.editor.text)

    def test_deleted_whole_and_back(self):
        for keys in ('backspace',), ('c-w',), ('c-u',), ('home', 'delete'), ('home', 'c-k'):
            e = t3_vim.editor()
            e.take('paste', self.LOG, None)
            for key in keys:
                e.key(key)
            self.assertEqual(e.text, '')
            e.key('c-_')
            self.assertEqual(e.text, self.LOG)

    def test_a_copy_from_the_talk_is_whole(self):
        app = self.app()
        other = self.LOG.replace('log', 'file\tx')
        for text in (self.LOG, other):
            t3_paste.pasted(text)
        text = f'see {self.LOG} and\n{other}, ok'
        app.thread.turnItems['mine'] = dict(id='mine', ordinal=10**6, status='completed', text=text,
                                            type='user_message', createdBy='user')
        app.thread.timeline = None
        for w in (120, 60, 24):
            rows = self.paint(app, w=w)
            y = next(y for y, row in enumerate(rows) if '❯ see' in row)
            end = next(i for i in range(y, len(rows)) if 'ok' in rows[i])
            self.assertNotIn('of some', ''.join(rows))
            got = self.mouse(app, ('press', (0, y)), ('drag', (w - 1, end)), ('release', (w - 1, end)))
            self.assertEqual(got.strip(), text, w)
        self.assertIn(f'❯ see {self.LABEL} and', ''.join(self.paint(app)))

    def test_a_drag_from_anywhere_in_its_label_has_all_of_it(self):
        app = self.app()
        t3_paste.pasted(self.LOG)
        app.thread.turnItems['mine'] = dict(id='mine', ordinal=10**6, status='completed',
                                            text=f'see {self.LOG} ok', type='user_message',
                                            createdBy='user')
        app.thread.timeline = None
        for w in (120, 24):
            rows = self.paint(app, w=w)
            top = next(y for y, row in enumerate(rows) if '[Pasted' in row)
            end = next(y for y in range(top, len(rows)) if '+79' in rows[y])
            left, right = rows[top].index('[Pasted'), rows[end].index('+79')
            for x, y in ((left, top), (left + 1, top), (left + 6, top), (right, end)):
                for a, b in (((x, y), (w - 1, end + 1)), ((w - 1, end + 1), (x, y))):
                    self.paint(app, w=w)
                    got = self.mouse(app, ('press', a), ('drag', b), ('release', b))
                    self.assertTrue((got or '').startswith(self.LOG + ' ok'), (w, a, b, got))
            self.paint(app, w=w)
            a, b = (left + 2, top), (left + 4, top)
            self.assertEqual(self.mouse(app, ('press', a), ('drag', b), ('release', b)), self.LOG)
            self.paint(app, w=w)
            app.pressed = None
            self.assertEqual(self.mouse(app, *[(kind, a) for kind in ('press', 'release') * 2]),
                             self.LOG)

    def test_two_of_them_and_a_copy(self):
        app = self.app()
        other = self.LOG.replace('log', 'file')
        app.key('paste', self.LOG)
        app.key('text', ' and ')
        app.key('paste', other)
        rows = self.paint(app)
        self.assertIn(f'{self.LABEL} and [Pasted text #2 +79 lines]', self.box(rows))
        y = next(y for y, row in enumerate(rows) if self.LABEL in row)
        got = self.mouse(app, ('press', (0, y)), ('drag', (90, y)), ('release', (90, y)))
        self.assertIn(self.LOG + ' and ' + other, got)

    def test_vim_takes_it_as_one_character_and_loses_nothing(self):
        rand = random.Random(7)
        keys = [*'hjklwbeWBE0$^xXdcyDCSpPuiaIAoOrJ~vVG%.fg<>', 'esc', 'esc', 'c-w', 'backspace', 'up',
                'left', 'right', 'home', 'end', 'c-_']
        for round_ in range(150):
            e = t3_vim.Vim('one (two)\nthree', folds=True)
            for step in range(40):
                key = rand.choice(keys)
                if rand.random() < .1:
                    # Never the same twice, which would open it
                    e.take('paste', self.LOG.replace(' a ', f' {step}a '), lambda *a: None)
                elif not e.take('key' if len(key) > 1 else 'text', key, lambda *a: None):
                    e.key(key) if len(key) > 1 else e.insert(key)
                self.assertTrue(0 <= e.at <= len(e.raw))
                # Whole or not at all
                self.assertEqual(e.text, t3_paste.unfold(e.raw))
                self.assertEqual(sorted(re.findall(r'40: (\d+a) line', e.text)),
                                 sorted(re.findall(r'79: (\d+a) line', e.text)))
                rows = e.layout(30)
                self.assertEqual(''.join(e.raw[a:b] for a, b in rows), e.raw.replace('\n', ''))
            while e.undo():
                pass
            self.assertEqual(e.text, 'one (two)\nthree')

    def test_an_editor_of_his_own_has_all_of_it(self):
        e = t3_vim.editor('')
        e.take('paste', self.LOG, None)
        e.insert(' x')
        e.become(self.LOG + ' y')
        self.assertEqual((e.text, len(e.raw)), (self.LOG + ' y', 3))
        e.become(self.LOG.replace('40:', 'forty:'))
        self.assertIn('forty:', e.raw)
        e.key('c-_')
        self.assertEqual(e.text, self.LOG + ' y')

    def test_in_the_talk(self):
        app = self.app()
        t3_paste.pasted(self.LOG)
        app.thread.turnItems = {
            'a': dict(id='a', ordinal=1, type='user_message', text=f'see {self.LOG} ok',
                      status='completed'),
            'b': dict(id='b', ordinal=2, type='user_message', status='completed',
                      text='typed\n' * 9)}
        app.thread.timeline = None
        rows = self.paint(app)
        self.assertTrue(any(f'see {self.LABEL} ok' in row for row in rows))
        self.assertEqual(sum('typed' in row for row in rows), 9)
        self.click(app, 4, next(y for y, row in enumerate(rows) if self.LABEL in row))
        app.follow, app.top = False, (0, 0)
        self.assertTrue(any('3: a line of some log' in row for row in self.paint(app)))
        self.assertEqual(app.sent()[0], f'see {self.LOG} ok')

    def test_a_question_and_a_new_thread(self):
        app = self.app()
        app.focus = dict(id='r', sent=True, typed=('', 0))
        app.focus_key('paste', self.LOG)
        self.assertEqual((app.editor.text, len(app.editor.raw)), (self.LOG, 1))
        app.focus = None
        app.editor.set('')
        app.open_panel('new')
        app.key('paste', self.LOG)
        self.assertEqual(app.typed(), self.LOG)
        self.assertTrue(any(self.LABEL in row for row in self.paint(app)))
        app.save_words()
        app.close_panel()
        app.open_panel('new')
        self.assertTrue(app.panel['text'].text.startswith(self.LOG))

    def test_the_file_is_private_and_stays_small(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(t3_paste.KNOWN, clear=True), \
                patch.object(t3_paste, 'BOOK', [None, None]):
            path = Path(d)/'pastes'
            t3_paste.follow(path)
            t3_paste.pasted('secret ' * 200)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertLess(path.stat().st_size, 150)
            path.write_text(path.read_text() + 'half a li\n[1]\n' + '["x", 900, "y"]\n' * 2500)
            t3_paste.follow(path)
            self.assertEqual(len(path.read_text().splitlines()), 1000)

    def test_a_character_of_ours_from_elsewhere(self):
        self.assertEqual(Keys().feed('\x1b[200~a\U00106000\x1b[201~\U00106000'.encode()),
                         [('paste', 'a\ufffd'), ('text', '\ufffd')])
        self.assertEqual(t3_vim.editor('a\U00106000').text, 'a\ufffd')
        self.assertEqual(t3_paste.shortened('a\U00106000'), 'a\ufffd')

    def test_a_large_one_does_not_hold_the_keys_up(self):
        app = self.app()
        app.key('paste', self.LOG * 300)  # half a megabyte
        self.paint(app)
        start = time.monotonic()
        for _ in range(20):
            app.key('text', 'x')
            self.paint(app)
        self.assertLess(time.monotonic() - start, 1)

    def test_a_log_full_of_the_line_another_starts_with(self):
        line = '=' * 100
        logs = ['\n'.join(f'{line}\n== {word} {n}\n{line}' for n in range(400))
                for word in ('step', 'stage')]
        t3_paste.pasted(logs[0])
        start = time.monotonic()
        self.assertEqual(t3_paste.shortened(logs[1]), logs[1])
        self.assertEqual(t3_paste.shortened(f'=={logs[0]}=='), f'=={t3_paste.fold(logs[0])}==')
        self.assertLess(time.monotonic() - start, 1)

    def test_a_file_named_on_the_line_after_one(self):
        app = self.app()
        app.key('paste', self.LOG + '\n')
        app.key('text', '@ge')
        self.assertEqual(app.typed_word(), ('@', 1, 'ge'))
        app.editor.set('')
        app.key('text', '/comp')
        app.key('paste', self.LOG)
        self.assertEqual(app.offering(), [])


class Freeze(Sample):
    def frozen(self, app):
        app.screen = app.frame(*app.size)
        app.key('key', 'm-c')
        return self.plain(app, *app.size)

    def test_it_says_so_and_either_key_ends_it(self):
        for key in ('esc', 'm-c'):
            app = self.app()
            for w in (40, 120):
                app.size = (35, w)
                self.assertIn('Frozen', self.frozen(app)[-1])
                self.assertLessEqual(width(self.plain(app, 35, w)[-1]), w)
                app.key('key', key)
                self.assertIn('Message', '\n'.join(self.plain(app, 35, w)))

    def test_draft_and_place_survive_a_stream(self):
        for back in (0, -4):
            app = self.app()
            app.size = (16, 80)
            app.editor.set('a draft')
            app.frame(16, 80)
            app.scroll(back) if back else None
            before = self.plain(app, 16, 80)
            shown = self.frozen(app)
            items = [dict(id=f'n{i}', ordinal=90 + i, type='assistant_message', runId='run',
                          text=f'later {i}') for i in range(3)]
            for seq, item in enumerate(items, 1):
                app.on_t3('thread ' + app.thread.id, dict(kind='event', sequence=seq, event=dict(
                    type='turn-item.updated', payload=item)))
                self.assertEqual(self.plain(app, 16, 80), shown)
            app.key('key', 'enter')
            app.key('key', 'esc')
            after = self.plain(app, 16, 80)
            self.assertIn('❯ a draft', after)
            if back:
                self.assertEqual(after[1:8], before[1:8])
                self.assertIn('3 new below', '\n'.join(after))
            else:
                self.assertIn('later 2', '\n'.join(after))

    def test_typing_ends_it_and_is_kept(self):
        for start in ('freeze', 'identify'):
            for kind in ('text', 'paste'):
                app = self.app()
                app.editor.set('a draft')
                app.screen = app.frame(*app.size)
                getattr(app, start)()
                app.key(kind, ' and more')
                self.assertEqual(app.editor.text, 'a draft and more')
                self.assertIn('❯ a draft and more', self.plain(app))

    def test_a_smaller_window_keeps_the_hint(self):
        app = self.app()
        self.frozen(app)
        for h in (1, 3, 20):
            self.assertIn('Frozen', self.plain(app, h, 60)[-1])

    def test_a_full_row_keeps_its_last_cell(self):
        """A terminal leaves the cursor on the last cell, so an erase after it takes it"""
        from unittest.mock import patch
        app = self.app()
        app.size, app.screen, app.cursor = (1, 10), [], None
        with patch.object(t3_ui.os, 'write', side_effect=lambda fd, data: len(data)) as wrote, \
                patch.object(t3_ui.sys, 'stdout'):
            app.write(['x' * 10])
        data = b''.join(c.args[1] for c in wrote.call_args_list)
        self.assertLess(data.rindex(b'\x1b[K'), data.index(b'x' * 10))


class Mail(Sample):
    A, B = (f'0000000{n}-0000-4000-8000-0000008d4b0{n}' for n in (1, 2))

    def rows(self, seen=0):
        now = time.time() - seen
        return [
            dict(name='alpha', target=self.A, on='pane', kind='claude', state='idle', where='w', host='pc',
                 seen=None),
            dict(name='Gear search', target='t3:' + demo_id('second'), on='t3', kind='t3', state='working',
                 where='MeioSim', host='pc', seen=None),
            dict(name='alpha', target=self.B + '@mac', on='pane', kind='claude', state='blocked', where='sims',
                 host='mac', seen=now),
            dict(name='Gear search', target=f't3:x-{self.B}@mac', on='t3', kind='t3', state='asking',
                 where='sims', host='mac', seen=now)]

    def choosing(self, query='', seen=0):
        app = self.app()
        app.key('text', '@')
        app.mail_jobs.get()[1](self.rows(seen))
        app.key('text', query) if query else None
        return app

    def message(self, n, to, state, text='words', **more):
        app_id = demo_id('claude')
        return dict(id=f'm{n}', at=n, text=text, state=state, to=to, **{'from': dict(
            kind='t3', id=app_id, name='Gear search', host='pc'), **more})

    def test_the_list_tells_twins_apart(self):
        app = self.choosing()
        text = '\n'.join(self.plain(app))
        for want in ('alpha            claude:8d4b01  Inbox only  w · idle',
                     f'gear-search      t3:{sample_id("second")[-6:]}  T3 turn  MeioSim · working',
                     'alpha@mac        claude:8d4b02  Inbox only  sims',
                     'gear-search@mac  t3:8d4b02  T3 turn  sims'):
            self.assertIn(want, re.sub(r'(?<=[0-9a-f]{6}) +|(?<=turn) +', '  ', text))
        # It is as old as the list, so it is never shown
        self.assertNotRegex(text, 'blocked|asking')

    def test_an_old_list_says_so_at_any_width(self):
        for seen, old in ((100, False), (130, True), (7300, True)):
            app = self.choosing(seen=seen)
            for w in (40, 60, 80, 120):
                rows = [r for r in self.plain(app, 35, w) if '@mac' in r]
                self.assertEqual(len(rows), 2)
                for row in rows:
                    self.assertLessEqual(width(row), w)
                    self.assertEqual(' old' in row, old, row)
                    self.assertRegex(row, 'claude:8d4b02|t3:8d4b02')
            self.assertEqual('list 2h old' in rows[0], seen == 7300)

    def test_what_the_list_shows_can_be_typed(self):
        for query, target in (('8d4b01', self.A), ('alpha@mac', self.B + '@mac'),
                              ('gear-search@mac', f't3:x-{self.B}@mac'),
                              ('t3:' + sample_id('second')[-6:], 't3:' + demo_id('second'))):
            app = self.choosing(query)
            self.assertEqual([r['target'] for r in app.matches()], [target], query)

    def test_the_to_line(self):
        for query, *want in (
                ('claude:8d4b01', 'To alpha', 'claude:8d4b01', 'inbox, does not wake',
                 'this machine'),
                ('alpha@mac', 'To alpha@mac', 'claude:8d4b02', 'inbox, does not wake', 'on mac'),
                ('gear-search@mac', 'To gear-search@mac', 't3:8d4b02', 'T3 queued turn', 'on mac')):
            app = self.choosing(query)
            app.key('key', 'enter')
            for word in want:
                self.assertIn(word, '\n'.join(self.plain(app)))
            for w in range(40, 100):
                row, = [r for r in self.plain(app, 35, w) if r.startswith(' To ')]
                self.assertLessEqual(width(row), w)
                self.assertIn(want[2], row)
                if '@mac' in query:
                    self.assertIn('@mac', row)

    def test_what_came_back_is_shown_not_what_was_typed(self):
        from unittest.mock import patch
        import agent_mail
        far = dict(kind='claude', id=self.B, name='Renamed since', host='mac')
        near = dict(kind='claude', id=self.A, name='alpha', host='pc')
        for to, state, want in ((far, 'waiting for mac', 'To renamed-since@mac · waiting for mac'),
                                (near, 'unread', "left in alpha's inbox · unread · not woken")):
            app = self.app()
            app.demo, app.machine = False, 'pc'
            app.editor.set('/mail typed@mac hello')
            with patch.object(agent_mail, 'send', return_value=self.message(1, to, state)):
                app.submit()
                run, done = app.mail_jobs.get()
                done(run())
            self.assertIn(want, app.footer(120))
            self.assertNotIn('typed', app.footer(120))
            app.notice = ''
            self.assertIn(f'{app.called(to)} · {state} · ctrl-n', app.footer(120))

    def test_only_this_machine_offers_r(self):
        t3 = dict(kind='t3', id='x-77aa01', name='Rings', host='pc')
        for host, state, offered in (
                ('pc', 'waiting, not given to T3: cold', True), ('pc', 'accepted by T3', False),
                ('mac', 'waiting for mac', False), ('mac', 'on mac, not given to T3: cold', False)):
            app = self.app()
            app.history, app.show_mail = [self.message(1, dict(t3, host=host), state)], True
            text = '\n'.join(self.plain(app))
            self.assertEqual('r retry' in text, offered, state)
            self.assertEqual(bool(app.retry_target), offered)
            self.assertIn('t3:77aa01', text)
            self.assertIn('To rings' + ('@mac' if host == 'mac' else ' '), text)
            self.assertIn(state, text)

    def test_a_long_state_is_all_there(self):
        app = self.app()
        state = 'on mac, not given to T3: open in a terminal (pid 1234): talk to it there or close it'
        app.history = [self.message(1, dict(kind='t3', id='x-77aa01', name='R' * 90, host='mac'),
                                    state)]
        app.show_mail = True
        for w in (40, 80):
            rows = self.plain(app, 35, w)
            self.assertTrue(all(width(r) <= w for r in rows))
            self.assertIn(state, ' '.join(r.strip() for r in rows))
            self.assertIn('t3:77aa01', '\n'.join(rows))

    def test_a_message_for_the_user_is_shown_once(self):
        app = self.app()
        to = dict(kind='user', id='user', name='the user', host='pc')
        m = self.message(1, to, 'read')
        app.history, app.inbox, app.show_mail = [m], [dict(m)], True
        text = '\n'.join(self.plain(app))
        self.assertEqual(text.count('words'), 1)
        self.assertIn('To the user  read', text)
        app.inbox[0]['from'] = dict(kind='codex', id=self.A, name='beta', host='pc')
        app.history = []
        self.assertIn('From beta  codex:8d4b01 · for you  read', '\n'.join(self.plain(app)))


class Started(Sample):
    def app(self, tid='claude'):
        app = super().app(tid)
        # A model that is gone is asked for again for 3s, which no test here needs
        real, app.offers = app.offers, lambda selection: app.client.models()
        app.real_offers = real
        self.run_jobs(app)
        return app

    def run_jobs(self, app, launch=None):
        """launch: what T3 says instead"""
        from unittest.mock import patch
        client = patch.object(app.client, 'launch', side_effect=launch) if launch else \
            patch.object(app.client, 'base', app.client.base)
        with client as mock:
            while not app.jobs.empty():
                run, done = app.jobs.get()
                try:
                    result = run()
                except Exception as error:
                    result = error
                done(result)
                self.process(app)
        app.changed()
        return mock

    def slash(self, app, text):
        app.editor.set(text)
        app.key('key', 'enter')
        self.run_jobs(app)

    def text(self, app, w=120):
        return '\n'.join(self.plain(app, 35, w))

    def files(self, app):
        return sorted(Path(app.cache_root).glob('cc-t3-ui/new-*'))


class Starting(Started):

    def test_new_copies_and_shows_what_it_copies(self):
        app = self.app('codex')
        self.slash(app, '/new Look at belts')
        text = self.text(app)
        self.assertIn('MeioSim · codex · GPT-6.3 Astra · high\n', text)
        self.assertNotIn('full-access', text)
        self.assertIn('❯ Look at belts', text)
        for w in (40, 60, 80):
            rows = self.plain(app, 24, w)
            self.assertTrue(all(width(r) <= w for r in rows))
            self.assertIn('high', '\n'.join(rows))
        app.key('key', 'enter')
        self.assertIn('@look-at-belts', self.plain(app)[0])
        self.assertIn('● starting', self.plain(app)[0])
        self.assertNotIn('t3:', self.plain(app)[0])
        self.run_jobs(app)
        t = app.thread.thread
        self.assertEqual((t['title'], t['runtimeMode'], t['modelSelection']['model']),
                         ('Look at belts', 'full-access', 'gpt-6.3-astra'))
        self.assertEqual(t['modelSelection']['options'],
                         [dict(id='reasoningEffort', value='high')])
        self.assertEqual([i['text'] for i in app.client.data[app.thread.id]['turnItems']][:1],
                         ['Look at belts'])
        self.assertEqual(self.files(app), [])
        app.key('key', 'c-g')
        self.assertEqual(app.thread.id, demo_id('codex'))

    def test_tab_changes_one_thing(self):
        app = self.app()
        self.slash(app, '/new')
        for keys in (['tab', 'tab', 'sonnet', 'enter'], ['tab', 'tab', 'tab', 'xhigh', 'enter'],
                     ['s-tab', 'max', 'enter']):
            for key in keys:
                app.key('key' if key in ('tab', 's-tab', 'enter') else 'text', key)
        self.assertIn('MeioSim · personal · Sonnet 5.6 · max\n', self.text(app))
        app.key('key', 'esc')
        self.assertIsNone(app.panel)
        self.assertEqual(app.thread.id, demo_id('claude'))
        self.assertEqual(len(app.client.data), 4)

    def test_what_is_typed_is_the_first_message(self):
        app = self.app()
        self.slash(app, '/new')
        app.key('text', 'Look at the belts, they')
        app.key('key', 's-enter')
        app.key('paste', 'one\n\ttwo\nthree')
        rows = self.plain(app)
        for row in ('❯ Look at the belts, they', '  one', '      two', '  three'):
            self.assertIn(row, rows)
        for h, w in ((35, 120), (12, 40), (8, 30)):
            self.assertEqual(len(self.plain(app, h, w)[:h]), h)
            self.assertTrue(0 < app.cursor[0] < h, (h, w, app.cursor))
        self.plain(app)
        for key in ('up', 'up', 'up', 'end'):
            app.key('key', key)
        app.key('text', ' slip')
        said = 'Look at the belts, they slip\none\n\ttwo\nthree'
        self.assertEqual(app.panel['text'].text, said)
        app.key('key', 'enter')
        self.assertIn('@look-at-the-belts,-they-slip', self.plain(app)[0])
        self.run_jobs(app)
        self.assertEqual([i['text'] for i in app.client.data[app.thread.id]['turnItems']][:1],
                         [said])

    def test_the_words_after_new_keep_their_lines(self):
        for text, want in (('/new fix\n\n    this', 'fix\n\n    this'), ('/new\nthat', 'that'),
                           ('/new', '')):
            app = self.app()
            self.slash(app, text)
            self.assertEqual(app.panel['text'].text, want)
        app.editor.set('/newer things\nhere')
        app.panel = None
        app.key('key', 'enter')
        self.assertIsNone(app.panel)

    def test_an_empty_one_and_the_names(self):
        app = self.app()
        self.slash(app, '/new')
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertRegex(app.thread.thread['title'], r'^New thread \d\d:\d\d$')
        self.assertEqual(app.client.data[app.thread.id]['turnItems'], [])
        for text, want in (('\n\n  Fix   it \nnow', 'Fix it'), ('x' * 80, 'x' * 50),
                           ('a word ' * 12, 'a word a word a word a word a word a word a word a'),
                           ('Then, ' + 'y' * 70, 'Then, ' + 'y' * 44),
                           ('\x1b[31mred', 'red')):
            self.assertEqual(title_of(text), want)

    def test_no_two_agents_of_one_name(self):
        app = self.app()
        name = app.shell.threads[demo_id('claude')]['title']
        for n in ('2', '3'):
            self.slash(app, f'/new {name.upper()}')
            app.key('key', 'enter')
            self.run_jobs(app)
            self.assertEqual(app.thread.thread['title'], f'{name.upper()} {n}')
            self.assertIn(f'Named {name.upper()} {n}', app.footer(120))
            self.process(app)

    def titled(self, app, title):
        """T3 has written one"""
        tid = app.thread.id
        app.on_t3('shell', dict(kind='thread.updated', location='active',
                                thread=dict(app.shell.threads[tid], title=title)))
        self.run_jobs(app)
        self.process(app)
        return app.shell.threads[tid]['title']

    def test_t3_writes_the_name_from_the_first_message_only(self):
        for words in ('My handover is queued, using Astra', ''):
            app = self.app()
            real, asked = app.client.command, []

            def command(kind, *a, **kw):
                asked.append((kind, kw.get('titleSeed')))
                return real(kind, *a, **{k: v for k, v in kw.items() if k != 'titleSeed'})
            app.client.command = command
            self.slash(app, '/new ' + words)
            app.key('key', 'enter')
            self.run_jobs(app)
            if not words:
                self.assertEqual(asked, [])
                app.key('text', 'the first words')
                app.key('key', 'enter')
                self.run_jobs(app)
            title = app.thread.thread['title']
            self.assertEqual(asked, [('message.dispatch', title)])
            app.thread.runs['r'] = dict(id='r', ordinal=1, status='completed')
            app.key('text', 'more')
            app.key('key', 'enter')
            self.run_jobs(app)
            self.assertEqual([seed for _, seed in asked[1:]], [None])

    def test_a_name_from_t3_that_is_taken_gets_a_number(self):
        taken = self.app().shell.threads[demo_id('codex')]['title']
        for wrote, kept in (('Switch agents', 'Switch agents'), (taken, taken + ' 2')):
            app = self.app()
            self.slash(app, '/new My handover is queued')
            app.key('key', 'enter')
            self.run_jobs(app)
            self.process(app)
            self.assertEqual(self.titled(app, 'My handover is queued'), 'My handover is queued')
            self.assertEqual(self.titled(app, wrote), kept)
            self.assertEqual(app.seeded, {})

    def test_rename(self):
        app = self.app()
        taken = app.shell.threads[demo_id('codex')]['title']
        self.slash(app, '/rename ring sizes')
        self.assertEqual(app.shell.threads[app.thread.id]['title'], 'ring sizes')
        self.slash(app, '/rename ' + taken)
        self.assertIn('not renamed: another agent is called', app.footer(120))
        self.assertEqual(app.shell.threads[app.thread.id]['title'], 'ring sizes')
        self.slash(app, '/rename')
        self.assertEqual(app.shell.threads[app.thread.id]['title'], 'A name from T3')
        self.assertEqual((app.editor.text, app.sending), ('', []))

    def test_a_name_from_a_terminal_and_a_launch_asked_for_before(self):
        from contextlib import nullcontext
        from unittest.mock import patch
        app = self.app()
        app.demo = False
        app.client.link_up = Mock()
        app.client.link_up.is_set.return_value = False
        with patch.object(t3_setup, 'live_names', return_value={'fix-tabs'}) as live, \
                patch.object(t3_setup, 'naming', nullcontext), \
                patch.object(app, 'know_accounts'), \
                patch.object(t3_ui, 'identity_colour', return_value=''):
            self.slash(app, '/new Fix tabs')
            app.key('key', 'enter')
            first = self.run_jobs(app, [t3_client.Uncertain('dropped')]).call_args.args
            self.assertEqual(first[1], 'Fix tabs 2')
            # It may be there by now, under that very name
            live.return_value = {'fix-tabs', 'fix-tabs-2'}
            app.on_t3('link', True)
            again = self.run_jobs(app, lambda *a, **k: demo_id('second')).call_args.args
        self.assertEqual(again, first)

    def test_new_from_a_thread_still_loading(self):
        for sample in ('codex', 'claude'):
            app = self.app(sample)
            app.thread.loaded, app.thread.thread = False, {}
            app.open_panel('new')
            self.assertEqual(app.panel['values']['selection'],
                             app.shell.threads[demo_id(sample)]['modelSelection'])

    def test_esc_keeps_it_for_the_next_new(self):
        app = self.app()
        self.slash(app, '/new half a\nthought')
        app.key('key', 'esc')
        self.assertIn('/new brings back', app.notice)
        self.slash(app, '/new')
        self.assertEqual(app.panel['text'].text, 'half a\nthought\n')
        app.key('key', 'c-u')
        app.panel['text'].set('')
        app.key('key', 'esc')
        self.slash(app, '/new')
        self.assertEqual(app.panel['text'].text, '')

    # accounts

    def two(self, app, default='work'):
        """Claude logged in on two accounts, as Jacob has it"""
        models = app.client.models()
        models = models[:2] + [dict(m, instance='claudeAgent_work') for m in models[:2]] + models[2:]
        app.client.models = lambda: models
        app.accounts.names = dict(claudeAgent='personal', claudeAgent_work='work', codex='codex')
        app.accounts.new = Mock(return_value=default)
        return app

    def test_new_starts_on_the_account_of_its_folder(self):
        app = self.two(self.app())
        self.slash(app, '/new Hello')
        app.accounts.new.assert_called_with(app.folder('meio'))
        self.assertIn('MeioSim · work · Opus 5.6 · high\n', self.text(app))
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.thread.thread['modelSelection'], dict(
            instanceId='claudeAgent_work', model='claude-opus-5-6',
            options=[dict(id='effort', value='high')]))
        self.assertIn('@hello  work', self.plain(app)[0])

    def test_enter_before_the_account_is_known(self):
        app = self.two(self.app())
        app.editor.set('/new Hello')
        app.key('key', 'enter')
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.thread.thread['modelSelection']['instanceId'], 'claudeAgent_work')

    def test_another_account_is_chosen_and_kept(self):
        app = self.two(self.app())
        self.slash(app, '/new')
        for key in ('tab', 'tab'):
            app.key('key', key)
        self.assertIn('● work', self.text(app))
        app.key('text', 'pers')
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertIn('MeioSim · personal · Opus 5.6 · high\n', self.text(app))
        for key in ('tab', 'tab', 'tab'):
            app.key('key', key)
        # Each model once, on the account chosen
        self.assertEqual([(r['text'], r['value']['instance']) for r in app.shown()],
                         [('Opus 5.6', 'claudeAgent'), ('Sonnet 5.6', 'claudeAgent'),
                          ('GPT-6.3 Astra', 'codex')])
        app.key('text', 'sonnet')
        app.key('key', 'enter')
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.thread.thread['modelSelection']['instanceId'], 'claudeAgent')

    def test_codex_and_back_is_the_same_account(self):
        app = self.two(self.app())
        self.slash(app, '/new')
        for word in ('astra', 'opus'):
            for key in ('s-tab', 's-tab') if word == 'astra' else ('tab', 'tab'):
                app.key('key', key)
            app.key('text', word)
            app.key('key', 'enter')
        self.assertIn('MeioSim · work · Opus 5.6', self.text(app))

    def test_an_account_t3_has_no_provider_for(self):
        app = self.two(self.app(), 'third')
        self.slash(app, '/new')
        self.assertIn('no provider for third', app.notice)
        self.assertIn('MeioSim · personal · Opus 5.6', self.text(app))
        app.key('text', 'words')
        app.key('key', 'enter')
        self.assertIsNone(self.launches(app))
        for again in range(2):
            self.assertIn('no provider for third, which this folder is on · enter starts it on '
                          'personal', app.footer(200))
            self.assertEqual(app.editor.text, 'words')
            if not again:
                # After a kill nobody has agreed to anything either
                self.assertTrue(app.starting['launch']['native'])
                app.launch()
                self.assertIsNone(self.launches(app))
        app.key('key', 'enter')
        self.assertEqual((self.launches(app), app.editor.text), (None, 'words'), 'held down')
        later(app)
        app.key('key', 'enter')
        self.assertEqual(self.launches(app)[2]['instanceId'], 'claudeAgent')

    def launches(self, app):
        """The jobs' one launch, as T3 was asked for it"""
        mock = self.run_jobs(app, lambda *a, **k: demo_id('second'))
        return mock.call_args and mock.call_args.args

    def test_no_provider_and_enter_at_once(self):
        app = self.two(self.app(), 'third')
        app.editor.set('/new fast')
        app.key('key', 'enter')
        app.key('key', 'enter')
        self.assertIsNone(self.launches(app))
        self.assertEqual((app.starting['state'], app.editor.text), ('failed', 'fast'))
        later(app)
        app.key('key', 'enter')
        self.assertEqual(self.launches(app)[2]['instanceId'], 'claudeAgent')

    def test_no_provider_is_nothing_to_a_chosen_account_or_codex(self):
        for keys in (('tab', 'tab', 'work', 'enter'), ('s-tab', 's-tab', 'astra', 'enter')):
            app = self.two(self.app(), 'third')
            self.slash(app, '/new')
            for key in keys:
                app.key('text' if key in ('work', 'astra') else 'key', key)
            app.key('key', 'enter')
            self.assertTrue(self.launches(app), keys)

    def test_paused_accounts_start_nothing(self):
        app = self.two(self.app())
        app.accounts.paused = Mock(side_effect=lambda name, folder: name == 'work')
        self.slash(app, '/new words')
        for _ in range(2):
            app.key('key', 'enter')
            self.assertIsNone(self.launches(app))
            self.assertIn('Not started: new work sessions are paused here', app.footer(200))
            self.assertEqual(app.editor.text, 'words')
        app.accounts.paused.assert_called_with('work', app.folder('meio'))
        # Lost on the way: it may be there, and only asking again tells
        app.accounts.paused.side_effect = None
        app.accounts.paused.return_value = False
        app.client.link_up = Mock()
        app.client.link_up.is_set.return_value = False
        app.key('key', 'enter')
        first = self.run_jobs(app, [t3_client.Uncertain('dropped')]).call_args.args
        app.accounts.paused.return_value = True
        app.on_t3('link', True)
        self.assertEqual(self.launches(app), first)

    def test_paused_claude_does_not_stop_codex(self):
        app = self.two(self.app('codex'))
        app.accounts.paused = Mock(return_value=True)
        self.slash(app, '/new words')
        app.key('key', 'enter')
        self.assertTrue(self.launches(app))

    def test_no_account_is_shown_before_it_is_known(self):
        app = self.two(self.app())
        app.editor.set('/new')
        app.key('key', 'enter')
        for _ in range(2):
            self.assertIn('MeioSim · account… · ', self.text(app))
            app.key('key', 'tab')
            app.key('key', 'tab')
            self.assertNotIn('● personal', self.text(app))
            app.key('key', 'esc')
            run, done = app.jobs.get()
            done(run())
        self.assertIn('MeioSim · work · ', self.text(app))
        app = self.two(self.app('codex'))
        app.editor.set('/new')
        app.key('key', 'enter')
        self.assertIn('MeioSim · codex · ', self.text(app))

    def test_words_kept_from_an_esc(self):
        app = self.app()
        for text in ('/new old words', '/new'):
            self.slash(app, text)
            app.key('key', 'esc')
            self.assertEqual(app.unsent, 'old words')
        # Words of its own: the old ones stay where they are
        self.slash(app, '/new other')
        self.assertEqual(app.panel['text'].text, 'other')
        app.key('key', 'esc')
        self.assertEqual(app.unsent, 'old words\nother')
        self.slash(app, '/new')
        app.key('text', 'only once')
        self.assertEqual(app.panel['text'].text, 'old words\nother\nonly once')
        app.key('key', 'esc')
        self.slash(app, '/new')
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual([i['text'] for i in app.client.data[app.thread.id]['turnItems']][:1],
                         ['old words\nother\nonly once'])

    def test_a_model_is_the_one_on_this_account(self):
        app = self.two(self.app())
        self.slash(app, '/model sonnet')
        self.assertEqual(app.thread.thread['modelSelection']['instanceId'], 'claudeAgent')
        self.assertEqual(app.notice, 'Now Sonnet 5.6 high')

    def test_the_account_is_in_the_thread_list(self):
        app = self.app()
        app.key('key', 'c-p')
        self.assertRegex(self.text(app), r'gear-search|Gear search .*personal  MeioSim')
        self.assertNotIn('personal', '\n'.join(self.plain(app, 35, 60)).split('Switch')[1])

    def test_the_first_message_waits_for_the_thread(self):
        app = self.app()
        self.slash(app, '/new do this')
        app.key('key', 'enter')
        app.key('text', 'half a thou')
        self.assertIn('Sent as soon as', app.footer(80))
        self.run_jobs(app)
        self.assertEqual([i['text'] for i in app.client.data[app.thread.id]['turnItems']
                          if i['type'] == 'user_message'][:1], ['do this'])
        self.assertEqual((app.editor.text, app.sending), ('half a thou', []))

    def test_a_refusal_loses_nothing(self):
        app = self.app()
        self.slash(app, '/new one')
        app.key('key', 'enter')
        app.key('text', 'two')
        app.key('key', 'enter')
        app.key('text', 'three')
        first = self.run_jobs(app, [t3_client.T3Error('no room')]).call_args.args[3]
        self.assertEqual(app.editor.text, 'one\n\ntwo\n\nthree')
        self.assertIn('Not started: no room', app.footer(100))
        self.assertIn('not started', self.plain(app)[0])
        app.key('key', 'enter')
        mock = self.run_jobs(app, [t3_client.T3Error('still not')])
        self.assertNotEqual(mock.call_args.args[3], first)
        self.assertEqual(app.editor.text, 'one\n\ntwo\n\nthree')
        self.assertEqual(len([p for p in self.files(app) if p.suffix == '.json']), 1)
        app.key('key', 'esc')
        self.assertEqual(app.thread.id, demo_id('claude'))
        app.key('key', 'c-y')
        self.assertEqual(app.editor.text, 'one\n\ntwo\n\nthree')
        self.assertEqual(self.files(app), [])

    def test_a_lost_reply_asks_with_the_same_id(self):
        app = self.app()
        app.client.link_up = Mock()
        app.client.link_up.is_set.return_value = False
        self.slash(app, '/new Fast')
        app.key('key', 'enter')
        first = self.run_jobs(app, [t3_client.Uncertain('dropped')]).call_args.args
        self.assertTrue(app.jobs.empty())
        app.on_t3('link', True)
        again = self.run_jobs(app, lambda *a, **k: demo_id('second')).call_args.args
        self.assertEqual(first, again)
        self.assertEqual(app.thread.id, demo_id('second'))

    def test_a_kill_makes_one_thread(self):
        app = self.app()
        self.slash(app, '/new one')
        app.key('key', 'enter')
        app.key('text', 'sent')
        app.key('key', 'enter')
        app.key('text', 'typed')
        app.save()
        cid = app.starting['launch']['cid']
        # What a kill leaves: the file, and no lock
        app.drafts.close()
        app.thread = app.starting = None
        again = t3_ui.App(app.client, mail=True)
        again.cache_root, again.link, again.demo = app.cache_root, True, True
        again.remember = Path(app.cache_root)/'cc-t3-ui/last-x'
        self.addCleanup(os.close, again.wake_r)
        self.addCleanup(again.leave)
        again.guard = app.guard
        again.client.subscribe('shell', '', {})
        self.process(again)
        self.assertEqual(again.starting['launch']['cid'], cid)
        # It was never given to T3, so it is the user's to send
        self.assertEqual((again.editor.text, again.sending), ('one\n\nsent\n\ntyped', []))
        self.run_jobs(again)
        self.assertEqual(again.thread.thread['title'], 'one')
        self.assertEqual(again.editor.text, 'one\n\nsent\n\ntyped')
        self.assertEqual((self.files(again), len(again.client.data)), ([], 5))

    def gone(self, app):
        """What a kill leaves: the file, and no lock"""
        app.save_words()
        app.words.close()
        app.words, app.unsent, app.panel = None, '', None

    def kept_words(self, app):
        return [json.loads(p.read_text())['text']
                for p in Path(app.cache_root).glob('cc-t3-ui/words-*.json')]

    def test_words_of_a_window_that_went_away(self):
        for closed in (False, True):
            app = self.app()
            self.slash(app, '/new half a\nthought')
            if closed:
                app.key('key', 'esc')
            self.gone(app)
            self.assertEqual(self.kept_words(app), ['half a\nthought'])
            self.slash(app, '/new')
            self.assertEqual(app.panel['text'].text, 'half a\nthought\n')
            app.key('key', 'enter')
            # In the thread's own file from here on
            self.assertEqual(self.kept_words(app), [])
            self.assertEqual([m['text'] for m in app.sending], ['half a\nthought'])

    def test_words_in_an_open_window_are_its_own(self):
        app = self.app()
        self.slash(app, '/new mine')
        app.save_words()
        held, app.words, app.panel = app.words, None, None
        self.slash(app, '/new')
        self.assertEqual(app.panel['text'].text, '')
        held.close()

    def test_a_typed_claude_only_says_there_are_words(self):
        app = self.app()
        values = dict(app.settings(), folder='/demo/MeioSim/sim')
        app.open_new(values, app.client.models())
        app.key('text', 'from here')
        app.key('key', 'esc')
        self.gone(app)
        app.open_new(dict(values, folder=''), app.client.models())
        self.assertNotIn('up brings', app.footer(120))
        app.open_new(values, app.client.models())
        self.assertIn('up brings it back', app.footer(120))
        self.assertEqual(app.panel['text'].text, '')
        app.key('text', 'x')
        app.key('key', 'up')
        self.assertEqual(app.panel['text'].text, 'x')
        app.key('key', 'backspace')
        app.key('key', 'up')
        self.assertEqual(app.panel['text'].text, 'from here')
        app.save_words()
        self.assertEqual(self.kept_words(app), ['from here'])
        app.panel['text'].set('')
        app.save_words()
        self.assertEqual(self.kept_words(app), [])

    def test_ctrl_d_in_the_new_box(self):
        app = self.app()
        app.running = True
        self.slash(app, '/new ab')
        app.key('key', 'c-d')
        self.assertTrue(app.running)
        app.panel['text'].set('')
        app.key('key', 'c-d')
        self.assertFalse(app.running)

    def test_with_nothing_to_copy(self):
        app = self.app()
        app.leave()
        app.picker = True
        app.open_panel('new')
        self.run_jobs(app)
        self.assertIn('MeioSim · personal · Opus 5.6 · high\n', self.text(app))
        app.close_panel()
        self.assertTrue(app.picker)
        app.shell.threads = {}
        app.open_panel('new')
        self.run_jobs(app)
        self.assertIn('MeioSim · personal · Opus 5.6 · medium\n', self.text(app))
        app.shell.projects = {}
        app.open_panel('new')
        self.assertIsNone(app.panel)
        self.assertIn('no projects', app.notice)

    def test_a_model_that_is_gone_is_not_used(self):
        app = self.app()
        app.thread.thread['modelSelection'] = dict(instanceId='claudeAgent', model='claude-old')
        app.editor.set('/new')
        app.key('key', 'enter')
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertIn('claude-old is no longer on offer', app.footer(120))
        self.assertEqual(len(app.client.data), 4)
        app.key('text', 'kept')
        app.key('key', 'tab')
        self.run_jobs(app)
        self.assertIn('claude-old is no longer on offer: Opus 5.6 instead', app.notice)
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.thread.thread['modelSelection']['model'], 'claude-opus-5-6')
        self.assertEqual((app.editor.text, app.starting), ('', None))
        self.assertEqual([i['text'] for i in app.client.data[app.thread.id]['turnItems']][:1],
                         ['kept'])

    def test_full_access_whatever_the_open_thread_has(self):
        app = self.app()
        app.thread.thread['runtimeMode'] = 'approval-required'
        self.slash(app, '/new')
        self.assertIn('MeioSim · personal · Opus 5.6 · high\n', self.text(app))
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.thread.thread['runtimeMode'], 'full-access')

    def test_a_t3_still_finding_its_providers(self):
        from unittest.mock import patch
        app = self.app()
        models = app.client.models()
        with patch.object(app.client, 'models', side_effect=[[], models[2:], models]), \
                patch.object(t3_client.time, 'sleep'):
            got = app.real_offers(app.thread.thread['modelSelection'])
        self.assertEqual(got, models)

    def test_enter_before_the_models_are_here(self):
        app = self.app()
        app.leave()
        app.shell.threads = {}
        app.open_panel('new')
        for kind, key in (('text', 'Early'), ('key', 'enter'), ('text', 'words')):
            app.key(kind, key)
        self.assertEqual(app.editor.text, 'words')
        self.run_jobs(app)
        t = app.thread.thread
        self.assertEqual((t['title'], t['modelSelection']['model'], t['runtimeMode']),
                         ('Early', 'claude-opus-5-6', 'full-access'))

    def test_ctrl_p_has_it_first_and_not_chosen(self):
        app = self.app()
        app.key('key', 'c-p')
        rows = self.plain(app)
        at = next(i for i, r in enumerate(rows) if '+ New thread' in r)
        self.assertIn('▎', rows[at + 1])
        app.key('text', 'review')
        self.assertNotIn('+ New thread', self.text(app))
        app.key('key', 'c-u')
        app.key('key', 'up')
        app.key('key', 'enter')
        self.assertEqual(app.panel['kind'], 'new')
        self.assertFalse(app.picker)

    def test_effort_model_and_mode_show_what_t3_says(self):
        app = self.app()
        self.slash(app, '/effort xhigh')
        self.assertEqual((app.editor.text, app.notice), ('', 'Now Opus 5.6 xhigh'))
        self.assertIn('Opus 5.6 xhigh', self.plain(app)[0])
        self.slash(app, '/model sonnet')
        self.assertEqual(app.notice, 'Now Sonnet 5.6 xhigh')
        self.slash(app, '/mode auto')
        self.assertEqual(app.notice, 'Now Sonnet 5.6 xhigh · auto')
        self.slash(app, '/mode auto')
        self.assertEqual(app.notice, 'Already auto')
        for want in (True, False):
            app.key('key', 's-tab')
            self.run_jobs(app)
            for w in (40, 120):
                self.assertEqual('plan  ● idle' in self.plain(app, 35, w)[0], want)
        self.assertEqual(app.thread.thread['interactionMode'], 'default')

    def test_no_change_and_a_refusal_are_said(self):
        from unittest.mock import patch
        for effect, want in ((None, 'it is still Opus 5.6 high'),
                             (t3_client.T3Error('no'), 'not changed: no')):
            app = self.app()
            with patch.object(app.client, 'set_model', side_effect=[effect]):
                self.slash(app, '/effort low')
            if app.changing:
                app.changing['until'] = 1
                app.changed()
            self.assertIn(want, app.notice)
            self.assertIn('Opus 5.6 high', self.plain(app)[0])

    def test_two_or_none_opens_the_list(self):
        app = self.app()
        self.slash(app, '/model claude')
        self.assertEqual(app.panel['kind'], 'model')
        self.assertIn('fits 2', app.notice)
        text = self.text(app)
        self.assertIn('Sonnet 5.6', text)
        self.assertNotIn('Astra', text)
        app.key('key', 'esc')
        self.slash(app, '/model nonsense')
        self.assertIn('nothing here is called "nonsense"', app.notice)
        self.assertIn('Astra', self.text(app))
        app.key('key', 'esc')
        self.slash(app, '/mode plan')
        self.assertIn('shift-tab', app.notice)
        self.assertEqual(app.thread.thread['modelSelection']['model'], 'claude-opus-5-6')

    def test_another_provider_is_asked_about(self):
        app = self.app()
        self.slash(app, '/model astra')
        self.assertIn('New Codex session, given this thread as text · enter again',
                      app.footer(100))
        self.assertEqual(app.editor.text, '/model astra')
        app.key('text', ' ')
        self.assertNotIn('New Codex', app.footer(100))
        app.editor.set('/model astra')
        self.slash(app, '/model astra')
        self.assertIn('New Codex', app.footer(100), 'held down')
        later(app)
        self.slash(app, '/model astra')
        self.assertEqual(app.notice, 'Now Astra high')
        self.assertEqual(app.thread.thread['modelSelection'], dict(
            instanceId='codex', model='gpt-6.3-astra',
            options=[dict(id='reasoningEffort', value='high')]))
        app.thread.runs['run']['status'] = 'running'
        self.slash(app, '/model sonnet')
        self.assertIn('has to wait', app.notice)
        app.thread.runs['run']['status'] = 'completed'
        self.slash(app, '/model')
        app.key('text', 'opus')
        app.key('key', 'enter')
        self.assertIn('Back to its Claude session', app.footer(100))
        later(app)
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.notice, 'Now Opus 5.6 high')
        self.assertIsNone(app.panel)

    def moved(self, claude, codex, on='codex'):
        """A thread that ran on Claude and then on Codex, each that many seconds ago"""
        app = self.app()
        p = app.client.data[app.thread.id]
        p['thread']['modelSelection'] = dict(instanceId=on, model=dict(
            codex='gpt-6.3-astra', claudeAgent='claude-opus-5-6')[on], options=[])
        p['providerThreads'].append(dict(id='c', driver='codex', providerInstanceId='codex',
                                         nativeThreadRef=dict(nativeId=SID)))
        p['runs'] = [dict(id=f'r{n}', ordinal=n, status='completed', providerThreadId=key,
                          requestedAt=stamp(ago), startedAt=stamp(ago), completedAt=stamp(ago))
                     for n, (key, ago) in enumerate((('p', claude), ('c', codex)), 1)]
        app.client.publish(app.thread.id)
        self.process(app)
        self.assertEqual(app.thread.sid(), SID)
        del app.guard  # the real one, but for its look at what runs here
        look = patch('t3_safety.holder', return_value=None)
        look.start()
        self.addCleanup(look.stop)
        return app

    def sent(self, app, text='go on'):
        app.key('text', text)
        app.key('key', 'enter')
        self.run_jobs(app)
        return [i['text'] for i in app.client.data[app.thread.id]['turnItems']
                if i['type'] == 'user_message' and i['text'].startswith('go')]

    def test_going_back_to_a_cold_session_is_said_once(self):
        app = self.moved(claude=4000, codex=5)
        self.slash(app, '/model opus')
        self.assertIn('Enter again to go back · Reloading its Claude session uses extra quota '
                      '(34k tokens)', ANSI.sub('', app.footer(100)))
        app.key('key', 'enter')
        self.assertIn('Enter again to go back', app.footer(100), 'held down')
        self.assertIsNone(app.warned)
        later(app)
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.notice, 'Now Opus 5.6')
        self.assertEqual(self.sent(app), ['go on'])
        # That was for one message
        self.assertIsNone(app.warned)

    def test_going_back_to_a_warm_session(self):
        app = self.moved(claude=60, codex=4000)
        self.slash(app, '/model opus')
        self.assertIn('Back to its Claude session, given what it missed', app.footer(100))
        later(app)
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(self.sent(app), ['go on'], 'the one it leaves is the cold one')

    def test_cold_by_the_time_of_the_message_or_moved_elsewhere(self):
        app = self.moved(claude=4000, codex=5, on='claudeAgent')
        self.assertEqual(self.sent(app), [])
        self.assertIn('Enter again to send · Reloading', app.footer(100))
        later(app)
        self.assertEqual(self.sent(app, ''), ['go on'])

    def test_the_warning_is_for_that_thread_and_session(self):
        app = self.moved(claude=4000, codex=5, on='claudeAgent')
        for n, warned in enumerate((('other', app.thread.next_session()[0]), (app.thread.id, SID))):
            app.warned = warned
            app.editor.set('')
            self.assertEqual(self.sent(app, f'go {n}'), [], warned)

    def test_what_every_sender_asks(self):
        t = self.moved(claude=4000, codex=5, on='claudeAgent').thread
        with self.assertRaises(t3_safety.Refused) as why:
            t3_safety.guard(t)()
        self.assertEqual(why.exception.kind, 'cold')
        t3_safety.guard(t, allow_cold=True)()
        with patch('t3_safety.check') as check:
            t3_safety.guard(t)()
        self.assertEqual([c.args[0] for c in check.call_args_list],
                         [SID, t.providerThreads['p']['nativeThreadRef']['nativeId']])
        self.assertTrue(check.call_args_list[0].kwargs['allow_cold'])
        # An account it was never on may share the home, and then T3 resumes the present one
        t.thread['modelSelection']['instanceId'] = 'claudeAgent_work'
        self.assertEqual(t.next_session()[0], SID)

    def test_a_sender_gets_the_session_that_t3s_short_answer_leaves_out(self):
        import agent_mail
        import t3_spawn
        app = self.moved(claude=4000, codex=5, on='claudeAgent')
        whole = app.client.data[app.thread.id]
        short = dict(whole, runs=whole['runs'][1:], providerThreads=whole['providerThreads'][1:])
        client = Mock()
        client.projection = lambda tid: dict(kind='snapshot', snapshotSequence=0, projection=short)

        def connect(t3):
            t3.client = client
            client.subscribe = lambda name, *_: t3.event(name, dict(
                kind='snapshot', snapshotSequence=1, projection=whole))
            t3.news = threading.Event()
            return t3
        with patch.object(t3_spawn.T3, '__enter__', connect):
            with t3_spawn.T3() as t3:
                seen = t3.thread(app.thread.id), agent_mail.Link(client).state(app.thread.id)
        for t in seen:
            self.assertEqual(t.next_session(), app.thread.next_session())
        # Only then: it is the whole thread that is sent
        whole['thread']['modelSelection']['instanceId'] = 'codex'
        with patch.object(t3_spawn.T3, '__enter__', connect), t3_spawn.T3() as t3:
            client.subscribe = Mock()
            t3.thread(app.thread.id), agent_mail.Link(client).state(app.thread.id)
        client.subscribe.assert_not_called()

    def test_a_change_in_a_turn_is_for_the_next(self):
        app = self.app()
        app.client.data[app.thread.id]['runs'][0]['status'] = 'running'
        app.thread.runs['run']['status'] = 'running'
        self.slash(app, '/effort low')
        self.assertIn('from the next turn', app.notice)


class Dialling(Started):
    """shift-up, shift-down, alt-p"""
    def app(self, *a):
        app = super().app(*a)
        app.with_models(lambda: None)
        self.run_jobs(app)
        self.told = []
        app.client.set_model = lambda tid, selection: self.told.append(selection)
        return app

    def ups(self, app, *keys):
        for key in keys:
            app.key('key', key)

    def set_to(self, app):
        """What T3 was told, in order"""
        self.run_jobs(app)
        efforts, self.now = [t3_setup.effort(s) for s in self.told], self.told[-1:]
        self.told.clear()
        return efforts

    def confirm(self, app):
        app.thread.thread['modelSelection'], = self.now
        app.changed()
        app.mind_dial()

    def test_the_first_press_waits_for_the_list(self):
        app = self.app()
        app.catalog = []
        self.ups(app, 's-down', 's-down')
        self.assertEqual(self.set_to(app), ['medium'])
        self.confirm(app)
        self.assertEqual(self.set_to(app), ['low'])

    def test_one_step_a_press(self):
        app = self.app()  # Opus 5.6 high
        self.ups(app, 's-up')
        self.assertIn('Effort xhigh', app.notice)
        self.assertEqual(self.set_to(app), ['xhigh'])
        self.confirm(app)
        self.assertIn('Now Opus 5.6 xhigh', app.notice)
        self.ups(app, 's-down')
        self.assertEqual(self.set_to(app), ['high'])
        self.assertFalse(app.sending or app.editor.text)

    def test_presses_faster_than_t3_count_all_and_go_as_one(self):
        app = self.app()
        self.ups(app, 's-down', 's-down')
        self.assertIn('Effort low', app.notice)
        self.assertEqual(self.set_to(app), ['medium'])
        self.confirm(app)
        self.assertEqual(self.set_to(app), ['low'])
        self.confirm(app)
        self.assertIsNone(app.dialled)
        # There and back before the first is known
        self.ups(app, 's-up', 's-down')
        self.assertEqual(self.set_to(app), ['medium'])
        self.confirm(app)
        self.assertEqual(self.set_to(app), ['low'])

    def test_one_kept_for_after_the_turn_is_counted_from(self):
        app = self.app()
        with patch.object(app, 'try_later', lambda: None):
            app.client.set_model = Mock(side_effect=t3_client.T3Error('it has an active turn'))
            for key, want in ('s-down', 'medium'), ('s-down', 'low'), ('s-up', 'medium'):
                self.ups(app, key)
                self.run_jobs(app)
                app.changed()
                app.mind_dial()
                self.assertIsNone(app.dialled)
                self.assertEqual(t3_setup.effort(app.waiting('modelSelection')), want)

    def test_a_message_right_after_goes_with_it(self):
        app = self.app()
        self.ups(app, 's-down', 's-up', 's-down', 's-down')
        app.key('text', 'go on')
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['go on'])
        app.client.command = lambda kind, *a, **k: self.told.append(
            {'options': [{'id': 'effort', 'value': kind}]})
        self.assertEqual(self.set_to(app), ['medium', 'low', 'message.dispatch'])

    def test_refused_during_a_turn_the_newest_is_what_waits(self):
        for model, keys, want in (
                ('claude-opus-5-6', ('s-down', 's-down'), 'low'),
                ('claude-sonnet-5-6', ('s-down',), 'medium')):
            app = self.app()
            was = app.thread.thread['modelSelection']
            app.client.set_model = Mock(side_effect=t3_client.T3Error('it has an active turn'))
            if model != was['model']:
                app.change('modelSelection', app.client.selection(
                    'claudeAgent', model, effort='high'))
            self.ups(app, *keys)
            app.key('text', 'go')
            app.key('key', 'enter')
            self.run_jobs(app)
            self.assertEqual(app.client.set_model.call_count, 2)
            kept = app.waiting('modelSelection')
            self.assertEqual((kept['model'], t3_setup.effort(kept)), (model, want))

    def test_a_model_on_its_way_stays(self):
        for at_once in (True, False):
            app = self.app()
            was = app.thread.thread['modelSelection']
            other = next(m for m in app.catalog if m['model'] == 'claude-sonnet-5-6')
            option, = [o for o in other['options'] if o['id'] == 'effort']
            with patch.dict(option, {'values': ['low', 'high']}):
                app.change('modelSelection', app.selected('model', other, was))
                self.ups(app, 's-down')
                self.assertIn('Effort low', app.notice, 'its steps, not those of the one before')
                if at_once:
                    app.key('text', 'go')
                    app.key('key', 'enter')
                else:
                    app.jobs.get()
                    app.thread.thread['modelSelection'] = app.changing['value']
                    app.changed()
                    app.mind_dial()
                self.run_jobs(app)
            self.assertEqual([(s['model'], t3_setup.effort(s)) for s in self.told],
                             [('claude-sonnet-5-6', 'high')] * at_once +
                             [('claude-sonnet-5-6', 'low')])

    def test_one_that_waits_does_not_undo_it_later(self):
        app = self.app()
        app.later[app.thread.id] = dict(modelSelection=app.client.selection(
            'claudeAgent', 'claude-sonnet-5-6', effort='max'))
        app.change('interactionMode', 'plan')
        self.ups(app, 's-down')
        app.key('text', 'go')
        app.key('key', 'enter')
        self.assertFalse(app.later[app.thread.id])
        self.run_jobs(app)
        self.assertEqual([(s['model'], t3_setup.effort(s)) for s in self.told],
                         [('claude-sonnet-5-6', 'xhigh')])

    def test_it_ends_at_the_ends_and_names_what_is_beyond(self):
        app = self.app()
        model = next(m for m in app.catalog or app.client.models()
                     if m['model'] == 'claude-opus-5-6')
        option, = [o for o in model['options'] if o['id'] == 'effort']
        with patch.dict(option, {'values': ['low', 'high', 'max', 'ultrathink']}):
            app.catalog = [model]
            self.ups(app, 's-up', 's-up')
            self.assertIn('max is the highest · /effort has ultrathink', app.notice)
            self.ups(app, 's-down', 's-down', 's-down')
            self.assertIn('low is the lowest', app.notice)
            self.assertEqual(app.dialled['value'], 'low')

    def test_a_model_that_would_read_all_again_asks(self):
        for model, asks in (('claude-opus-5-5', 0), ('claude-opus-5', 1), ('claude-opus-4-8', 1),
                            ('claude-sonnet-5-5-20261001', 0), ('claude-sonnet-5-20261001', 1),
                            ('claude-fable-5-1', 0), ('claude-fable-5', 1), ('gpt-6.2-sol', 0),
                            ('claude-mythos-6', 0), (None, 0)):
            self.assertEqual(t3_dial.steady(model), not asks, model)
        app = self.app()
        with patch.object(t3_dial, 'steady', lambda model: False):
            self.ups(app, 's-up')
        self.assertEqual((app.panel['kind'], app.dialled), ('effort', None))
        self.assertIn('reads the whole talk again', app.notice)

    def test_the_list_of_models_leaves_the_draft_alone(self):
        for made in t3_input.Editor, t3_vim.Vim:
            app = self.app()
            app.editor = made('a draft')
            self.ups(app, 'm-p')
            self.assertEqual(app.panel['kind'], 'model')
            self.ups(app, 'esc')
            self.assertEqual((app.panel, app.editor.text), (None, 'a draft'))
            self.assertEqual(app.editor.mode, 'INSERT' if made is t3_vim.Vim else '')

    def test_in_the_panel_of_a_new_thread(self):
        app = self.app()
        before = app.thread.thread['modelSelection']
        app.open_panel('new', 'first words')
        self.run_jobs(app)
        self.ups(app, 's-up')
        self.assertEqual(t3_setup.effort(app.panel['values']['selection']), 'xhigh')
        self.ups(app, 'm-p')
        self.assertEqual(app.panel['field'], 'model')
        self.ups(app, 'esc')
        self.assertEqual((app.panel['field'], app.panel['text'].text), (None, 'first words'))
        self.assertIsNone(app.dialled)
        self.assertEqual(app.thread.thread['modelSelection'], before)

    def test_not_in_what_is_only_read_nor_over_a_question(self):
        app = self.app()
        with patch.object(app, 'only_reads', lambda: True):
            self.ups(app, 's-up', 'm-p')
        self.assertEqual((app.panel, app.dialled), (None, None))
        app = self.app('permission')
        app.enter_focus()
        self.ups(app, 's-up', 'm-p')
        self.assertEqual((app.panel, app.dialled), (None, None))


class Later(Started):
    BUSY = t3_client.T3Error('Thread x has an active turn. Stop the current turn to change the '
                             'runtime mode.')

    def turn(self, app, status):
        """T3's word that the turn is in this state"""
        app.client.data[app.thread.id]['runs'][0]['status'] = status
        app.client.publish(app.thread.id)
        self.process(app)

    def refused(self, app, *also):
        from unittest.mock import patch
        self.turn(app, 'running')
        with patch.object(app.client, 'set_runtime', side_effect=[self.BUSY, *also]) as mock:
            self.slash(app, '/mode approval-required')
        return mock

    def test_a_mode_waits_for_the_turn(self):
        app = self.app()
        self.refused(app)
        text = self.text(app)
        self.assertIn('approval-required after this turn', text)
        self.assertNotIn('Now ', text)
        self.assertEqual(app.thread.thread['runtimeMode'], 'full-access')
        app.later_at = 0
        app.changed()
        self.assertTrue(app.jobs.empty(), 'asked again during the turn')
        self.turn(app, 'completed')
        app.changed()
        self.assertNotIn('Now ', self.text(app))
        self.run_jobs(app)
        self.assertEqual(app.thread.thread['runtimeMode'], 'approval-required')
        self.assertIn('Now Opus 5.6 high · approval-required', self.text(app))
        self.assertNotIn('after this turn', self.text(app))

    def test_a_queued_message_may_go_first_and_it_says_so(self):
        from unittest.mock import patch
        app = self.app()
        self.refused(app)
        app.thread.runs['q'] = dict(id='q', ordinal=2, status='queued', userMessageId='m')
        self.assertIn('approval-required after the queue', self.text(app))
        # The next turn began before T3 was asked
        app.thread.runs = {'run': dict(app.thread.runs['run'], status='completed')}
        app.later_at = 0
        with patch.object(app.client, 'set_runtime', side_effect=[self.BUSY]):
            app.changed()
            self.run_jobs(app)
        self.assertEqual(app.waiting('runtimeMode'), 'approval-required')
        self.assertGreater(app.later_at, time.monotonic())

    def test_choosing_the_old_one_drops_it(self):
        app = self.app()
        self.refused(app)
        self.slash(app, '/mode full-access')
        self.assertEqual(app.notice, 'Stays as it is')
        self.assertFalse(app.waiting('runtimeMode'))

    def test_it_is_applied_from_another_thread(self):
        app = self.app()
        first = app.thread.id
        self.refused(app)
        row = app.shell.threads[first]
        row['activityRunStatus'] = 'running'
        app.open(demo_id('codex'))
        self.process(app)
        self.run_jobs(app)
        app.later_at = 0
        app.changed()
        self.assertEqual(app.client.data[first]['thread']['runtimeMode'], 'full-access')
        app.shell.threads[first]['activityRunStatus'] = 'completed'
        app.changed()
        self.run_jobs(app)
        self.assertEqual(app.client.data[first]['thread']['runtimeMode'], 'approval-required')
        self.assertFalse(any(app.later.values()))

    def test_another_refusal_is_not_kept(self):
        from unittest.mock import patch
        app = self.app()
        with patch.object(app.client, 'set_runtime', side_effect=[t3_client.T3Error('gone')]):
            self.slash(app, '/mode auto')
        self.assertIn('not changed: gone', app.notice)
        self.assertFalse(app.later)


class Busy(Sample):
    def running(self):
        app = self.app()
        app.thread.runs['run'].update(status='running')
        return app

    def queue(self, *texts, app=None, **fields):
        """A turn that runs, and these behind it"""
        app = app or self.running()
        for n, text in enumerate(texts):
            app.thread.runs[f'q{n}'] = dict(id=f'q{n}', ordinal=n + 2, status='queued',
                                            queuePosition=n, userMessageId=f'm{n}', **fields)
            app.thread.messages[f'm{n}'] = dict(id=f'm{n}', text=text, createdBy='user')
        while not app.jobs.empty():
            app.jobs.get()
        return app


class Recall(Busy):
    LINE = 'earlier message · esc or down goes back'
    ASKED = 'Why does the gear search put the same unique ring on both hands?'

    def test_an_earlier_message_says_what_it_is(self):
        for key in ('esc', 'down'):
            app = self.running()
            app.key('key', 'up')
            self.assertEqual(app.editor.text, self.ASKED)
            self.assertIn(self.LINE, app.footer(80))
            jobs = app.jobs.qsize()
            app.key('key', key)
            self.assertEqual((app.editor.text, app.recall), ('', None))
            self.assertNotIn(self.LINE, app.footer(80))
            self.assertEqual(app.jobs.qsize(), jobs, 'it stopped the turn')
            self.assertIsNone(app.stopping)
            app.key('key', 'esc')
            self.assertEqual(app.stopping, 'run')

    def test_once_edited_it_is_a_draft(self):
        app = self.running()
        app.key('key', 'up')
        app.key('text', '!')
        self.assertNotIn(self.LINE, app.footer(80))
        app.key('key', 'esc')
        self.assertEqual((app.editor.text, app.stopping), (self.ASKED + '!', 'run'))

    def up_and_down(self, app, draft):
        app.key('key', 'up')
        self.assertEqual(app.editor.text, self.ASKED)
        app.key('key', 'down')
        self.assertEqual((app.editor.text, app.editor.at), (draft, len(draft)))

    def test_down_brings_the_draft_back(self):
        for draft in ('half a thought', 'two\nlines'):
            app = self.running()
            app.key('paste', draft)
            app.editor.at = 1
            self.up_and_down(app, draft)
            app.editor.at = 1
            app.key('key', 'up')
            app.key('key', 'esc')
            self.assertEqual((app.editor.text, app.stopping), (draft, None))
            # At the end of what there is, neither key takes it away
            app.key('key', 'down')
            self.assertEqual(app.editor.text, draft)

    def test_up_in_the_second_line_is_only_the_cursor(self):
        app = self.running()
        app.key('paste', 'two\nlines')
        app.key('key', 'up')
        self.assertEqual((app.editor.text, app.recall), ('two\nlines', None))

    def test_cleared_text_is_first(self):
        app = self.running()
        app.key('text', 'not yet')
        app.key('key', 'c-c')
        self.assertEqual(app.editor.text, '')
        app.key('text', 'other')
        for key, text in (('up', 'not yet'), ('up', self.ASKED), ('down', 'not yet'),
                          ('down', 'other')):
            app.key('key', key)
            self.assertEqual(app.editor.text, text)

    def test_cleared_text_comes_before_the_queue(self):
        app = self.running()
        app.thread.runs['q'] = dict(id='q', ordinal=2, status='queued', userMessageId='m')
        app.thread.messages['m'] = dict(id='m', text='do that next', createdBy='user')
        app.key('text', 'not yet')
        app.key('key', 'c-c')
        self.assertNotIn('Press up', '\n'.join(self.plain(app)))
        app.key('key', 'up')
        self.assertEqual(app.editor.text, 'not yet')

    def test_what_is_queued_after_a_clearing_comes_first(self):
        app = self.queue('first')
        app.key('text', 'not yet')
        app.key('key', 'c-c')
        self.queue('first', 'second', app=app)
        self.assertIn('Press up to edit queued messages', '\n'.join(self.plain(app)))
        self.up(app)
        self.assertEqual(app.editor.text, 'first\nsecond')

    def test_a_draft_hidden_by_a_message_that_is_sent_is_not_lost(self):
        app = self.running()
        app.key('text', 'half')
        app.key('key', 'up')
        app.key('text', ' again')
        self.assertEqual(app.record()['cleared'][-1][1], 'half')
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], [self.ASKED + ' again'])
        self.assertEqual(app.editor.text, '')
        app.key('key', 'up')
        self.assertEqual(app.editor.text, 'half')

    def test_what_is_saved_is_the_draft_and_not_what_is_shown(self):
        app = self.running()
        app.key('text', 'half')
        app.key('key', 'up')
        self.assertEqual(app.record()['draft'], 'half')
        app.put_back('failed')
        self.assertEqual(app.editor.text, 'failed\n\nhalf')

    def test_ctrl_s_puts_aside_and_sends_nothing(self):
        app = self.running()
        app.key('text', 'half a thought')
        app.key('key', 'c-s')
        self.assertEqual((app.editor.text, app.sending), ('', []))
        self.assertIn('text put aside · ctrl-s brings it back', app.footer(80))
        app.key('text', 'quick question')
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['quick question'])
        self.assertEqual(app.editor.text, '')
        app.key('key', 'c-s')
        self.assertEqual((app.editor.text, app.stash), ('half a thought', ''))
        # With both, they change places
        app.key('key', 'c-s')
        app.key('text', 'b')
        app.key('key', 'c-s')
        self.assertEqual((app.editor.text, app.stash), ('half a thought', 'b'))
        self.assertEqual(len(app.sending), 1)

    def test_what_was_put_aside_outlives_the_ui(self):
        app = self.running()
        app.key('text', 'one')
        app.key('key', 'c-c')
        app.key('text', 'two')
        app.key('key', 'c-s')
        tid = app.thread.id
        app.open(demo_id('codex'))
        self.assertEqual((app.stash, app.cleared), ('', []))
        app.open(tid)
        self.assertEqual((app.stash, [c[1] for c in app.cleared]), ('two', ['one']))

    def sent(self, app, key, text='turn left'):
        app.key('text', text)
        app.key('key', key)
        return [m['now'] for m in app.sending]

    def test_enter_is_for_this_turn_and_tab_for_the_next(self):
        self.assertIn('enter sends · tab queues · ctrl-enter cuts in', self.running().footer(120))
        self.assertIn('enter sends · tab queues…', self.running().footer(80))
        for key, text, now in (('enter', 'turn left', True), ('tab', 'turn left', False),
                               ('enter', '/compact', False), ('enter', '/deploy it', False),
                               ('enter', '/home/x is it', True)):
            app = self.running()
            self.assertEqual(self.sent(app, key, text), [now], (key, text))
            self.assertEqual(app.editor.text, '')

    def cut(self, app, *keys):
        app.guard = lambda *a: lambda: None
        app.do = lambda run, done: run()
        app.client.command = Mock()
        for key in keys:
            app.key('key', key)
        return [(c.args[0], c.kwargs.get('text') or c.kwargs.get('queuedRunId'),
                 c.kwargs.get('holdQueue')) for c in app.client.command.call_args_list]

    def test_send_now_takes_the_queue_with_it(self):
        for keys in (['c-enter'], ['c-x', 'c-s']):
            for tool, want in ((True, [('message.dispatch', 'now', None),
                                       ('queued-message.promote-to-steer', 'q', None)]),
                               (False, [('message.dispatch', 'now', None),
                                        ('run.interrupt', None, None)])):
                app = self.running()
                run, side = app.thread.runs['run'], app.sidebar
                app.thread.turnItems['tool'] = dict(
                    id='tool', ordinal=98, type='command_execution', runId=run['id'],
                    status='running' if tool else 'completed')
                for q, who, text in (('q', 'user', 'mine'), ('a', 'agent', 'theirs'),
                                     ('c', 'user', '/compact')):
                    app.thread.runs[q] = dict(id=q, ordinal=9, status='queued', userMessageId=q)
                    app.thread.messages[q] = dict(id=q, text=text, createdBy=who)
                app.key('text', 'now')
                self.assertEqual(self.cut(app, *keys), want, (keys, tool))
                self.assertIn('q', app.eager)
                self.assertFalse({'a', 'c'} & set(app.eager))
                self.assertEqual((app.sidebar, app.stash, app.editor.text), (side, '', ''))

    def test_send_now_leaves_a_turn_that_has_not_read_its_message(self):
        now = datetime.now(timezone.utc)
        for status, ago, cuts in (('starting', None, False), ('running', 0, False),
                                  ('running', 5, True)):
            app = self.running()
            app.thread.turnItems = {'n': dict(id='n', ordinal=9, runId='run', status='completed',
                                              type='notification')}
            app.thread.runs['run'].update(status=status, startedAt=ago is not None and (
                now - timedelta(seconds=ago)).isoformat() or None)
            app.key('text', 'now')
            self.assertEqual('run.interrupt' in [c[0] for c in self.cut(app, 'c-enter')], cuts,
                             (status, ago))
            self.assertEqual(len(app.eager), 1)

    def test_send_now_stops_no_turn_that_nothing_would_follow(self):
        """It has the message. Stopped, it would not answer it, nor would another turn"""
        for queued, typed, cuts in ((False, '', False), (True, '', True), (False, 'now', True)):
            app = self.running()
            app.thread.runs['run']['startedAt'] = '2026-12-24T05:00:00Z'
            app.thread.turnItems['m'] = dict(id='m', ordinal=99, type='user_message', runId='run',
                                             messageId='m', status='pending', inputIntent='steer')
            app.eager['m'] = 'run'
            if queued:
                self.queue('one', app=app)
            app.key('text', typed)
            self.assertEqual('run.interrupt' in [c[0] for c in self.cut(app, 'c-enter')], cuts,
                             (queued, typed))
            self.assertEqual('reads it next' in '\n'.join(self.plain(app)), not cuts)

    def test_send_now_never_answers_nor_stops_for_nothing(self):
        self.assertEqual(self.cut(self.running(), 'c-enter'), [])
        app = self.running()
        app.thread.pending = lambda: [({}, {})]
        app.key('text', 'now')
        self.assertEqual(self.cut(app, 'c-enter'), [('message.dispatch', 'now', None)])
        self.assertEqual(app.eager, {})

    def test_ctrl_x_and_ctrl_s_apart_are_their_own(self):
        app = self.running()
        side = app.sidebar
        app.key('text', 'later')
        app.key('key', 'c-x')
        app.crossed -= 2
        app.key('key', 'c-s')
        self.assertEqual((app.sidebar, app.stash), (not side, 'later'))

    def test_a_compaction_is_left_alone(self):
        app = self.running()
        app.thread.runs['run']['userMessageId'] = 'm'
        app.thread.messages['m'] = dict(id='m', text='/compact', createdBy='user')
        self.assertEqual(self.asked(app, 'one'), [('message.dispatch', 'one', None)])

    def test_one_queued_behind_a_turn_is_handed_over_once_a_turn(self):
        for key, asks in (('enter', ['run', 'next']), ('tab', [])):
            app = self.running()
            app.do = lambda run, done: run()
            app.guard = lambda *a: lambda: None
            app.client.command = Mock()
            self.sent(app, key)
            mid = app.client.command.call_args.kwargs['messageId']
            app.client.command.reset_mock()
            for n in range(4):
                if n == 2:
                    app.thread.runs['run']['status'] = 'completed'
                    app.thread.runs['next'] = dict(id='next', ordinal=8, status='starting')
                app.on_t3(app.stream(app.thread), dict(
                    kind='event', sequence=app.thread.sequence + 1, event=dict(
                        type='run.updated', payload=dict(
                            id='q', ordinal=9, status='queued', userMessageId=mid))))
            got = [c for c in app.client.command.call_args_list
                   if c.args[0] == 'queued-message.promote-to-steer']
            self.assertEqual([(c.kwargs['queuedRunId'], c.kwargs['targetRunId']) for c in got],
                             [('q', run) for run in asks], key)

    def test_a_message_stopped_before_it_was_read_comes_back(self):
        for typed, started, who, box, up in (
                ('', None, 'user', 'do it', None), ('next', None, 'user', 'next', 'do it'),
                ('', '2026-12-24T05:00:00Z', 'user', '', None), ('', None, 'agent', '', None)):
            app = self.running()
            app.thread.runs['run']['status'] = 'completed'
            app.thread.runs['new'] = new = dict(id='new', ordinal=9, status='starting',
                                                userMessageId='m', startedAt=started)
            app.thread.messages['m'] = dict(id='m', text='do it', createdBy=who)
            app.stopping = 'new'
            app.list_do = lambda run, done: done(run())
            app.key('text', typed)
            before = len(app.cleared)
            with patch('t3_link.heard', return_value=True):
                for status in ('starting', 'interrupted', 'interrupted'):
                    app.on_t3(app.stream(app.thread), dict(
                        kind='event', sequence=app.thread.sequence + 1, event=dict(
                            type='run.updated', payload=dict(new, status=status))))
            self.assertEqual(app.editor.text, box)
            self.assertEqual([text for _, text in app.cleared[before:]], [up] if up else [])
            self.assertIsNone(app.stopping)
            if up:
                app.key('key', 'c-u')
                app.key('key', 'up')
                self.assertEqual(app.editor.text, up)

    def in_a_row(self, answers=()):
        """Three sent one after the other, and what T3 was told: a queue row by its message"""
        app, told = self.running(), []
        app.do = lambda run, done: done(self.tried(run))
        app.guard = lambda *a: lambda: None
        answers = list(answers)

        def command(kind, *a, **k):
            told.append((k.get('text') or k['queuedRunId'], k.get('deliveryIntent', '')
                         if kind == 'message.dispatch' else kind.partition('-to-')[2]))
            if kind != 'message.dispatch' and answers and (answer := answers.pop(0)):
                raise answer
        app.client.command = command
        for text in ('one', 'two', 'three'):
            app.key('text', text)
            app.key('key', 'enter')
        self.mids = list(app.eager)
        return app, told

    @staticmethod
    def tried(run):
        try:
            return run()
        except Exception as error:
            return error

    def in_t3(self, app, kind, **payload):
        app.on_t3(app.stream(app.thread), dict(
            kind='event', sequence=app.thread.sequence + 1, event=dict(
                type=kind + '.updated', payload=payload)))

    def queued_in_t3(self, app, n, status='queued'):
        self.in_t3(app, 'run', id=f'q{n}', ordinal=20 + n, queuePosition=n, status=status,
                   userMessageId=self.mids[n])

    def test_no_message_passes_one_that_still_waits(self):
        app, told = self.in_a_row()
        # Whether T3 steered or queued the first is not known yet
        self.assertEqual(told, [('one', 'auto'), ('two', ''), ('three', '')])
        del told[:]
        for n in range(3):
            self.queued_in_t3(app, n)
        # Its yes is no proof that it has gone in. That it left the queue is
        for n in range(3):
            self.assertEqual([row for row, _ in told], [f'q{i}' for i in range(n + 1)])
            self.queued_in_t3(app, n, 'cancelled')
        del told[:]
        app.key('text', 'four')
        app.key('key', 'enter')
        self.assertEqual(told, [('four', 'auto')])

    def three_queued(self, *answers):
        app, told = self.in_a_row(answers)
        app.thread.messages.update({mid: dict(id=mid, text=text, createdBy='user')
                                    for mid, text in zip(self.mids, ('one', 'two', 'three'))})
        app.thread.runs.update({f'q{n}': dict(id=f'q{n}', ordinal=20 + n, queuePosition=n,
                                              status='queued', userMessageId=self.mids[n])
                                for n in range(3)})
        del told[:]
        app.hurry()
        self.assertEqual([row for row, _ in told], ['q0'])
        del told[:]
        return app, told

    @staticmethod
    def waiting(app):
        app.size = 35, 100
        return [ANSI.sub('', row).rstrip() for row in app.waiting_rows(100)]

    def test_what_t3_does_not_move_up_stays_queued_and_in_order(self):
        for answer, again in ((t3_client.Uncertain('no answer'), ['q0']),
                              (t3_client.Unsent('not connected to T3'), ['q0']),
                              (t3_client.T3Error('Target run r cannot be steered.'), [])):
            app, told = self.three_queued(answer)
            self.assertEqual(self.waiting(app), ['❯ one', '❯ two', '❯ three',
                                                 '  ⎿  Queued · ctrl-enter to send now'], answer)
            app.hurry()
            self.assertEqual([row for row, _ in told], again, answer)
            # The next turn starts with the first, and is given the others
            del told[:]
            app.thread.runs['run']['status'] = 'completed'
            app.thread.runs['q0']['status'] = 'running'
            for n in (1, 2):
                app.hurry()
                self.assertEqual([row for row, _ in told], [f'q{i + 1}' for i in range(n)], answer)
                self.assertEqual(self.waiting(app), ['❯ two', '❯ three'][n - 1:], answer)
                app.thread.runs[f'q{n}']['status'] = 'cancelled'

    def test_moved_up_as_typed_whatever_order_t3_queues_them_in(self):
        app, told = self.three_queued()
        app.thread.runs['q0']['status'] = 'cancelled'
        app.thread.runs['run']['status'] = 'completed'
        app.thread.runs['next'] = dict(id='next', ordinal=15, status='starting')
        # Too late for the turn that ended: T3 puts it behind the others
        app.thread.runs['again'] = dict(app.thread.runs['q0'], id='again', queuePosition=9,
                                        ordinal=30, status='queued')
        for want in ('again', 'q1', 'q2'):
            app.hurry()
            self.assertEqual(told[-1][0], want)
            app.thread.runs[want]['status'] = 'cancelled'

    def test_what_is_held_goes_first_and_in_the_same_turn(self):
        now = [('queue.resume', None), ('message.dispatch', 'and this')]
        for key, want in (('enter', now), ('m-q', now[:1])):
            app = self.queue('one', '/compact', 'two', queueHeld=True)
            app.thread.runs['run']['status'] = 'completed'
            app.do = lambda run, done: done(run())
            app.guard = lambda *a: lambda: told.append(('guard', None))
            told, app.client.command = [], Mock(side_effect=lambda kind, *a, **kw: told.append(
                (kind, kw.get('text'))))
            if key != 'm-q':
                app.key('text', 'and this')
            app.key('key', key)
            self.assertEqual([x for x in told if x[0] != 'guard'], want, key)
            self.assertEqual(told[0][0], 'guard')
            self.assertEqual(list(app.eager)[:2], ['m0', 'm2'], key)
            self.assertEqual(len(app.eager), 2 + (key == 'enter'), key)
            if key == 'enter':
                self.assertNotIn('deliveryIntent', app.client.command.call_args.kwargs)

    def test_a_held_queue_puts_nothing_into_a_turn_that_asks_or_stops(self):
        for state, intent in (('asks', None), ('stops', None), ('runs', 'auto')):
            app = self.queue('/compact', queueHeld=True)
            app.guard = lambda *a: lambda: None
            app.do = lambda run, done: done(run())
            app.client.command = Mock()
            if state == 'asks':
                app.thread.pending = lambda: [(dict(id='r', status='pending'), {})]
            app.stopping = 'run' if state == 'stops' else None
            app.put_in('new')
            [sent] = [c for c in app.client.command.call_args_list if c.args[0] == 'message.dispatch']
            self.assertEqual(sent.kwargs.get('deliveryIntent'), intent, state)

    def test_a_held_queue_t3_does_not_let_go_of_loses_nothing(self):
        for error, sent in ((t3_client.T3Error('Continue the limited thread first.'), 1),
                            (t3_client.Unsent('not connected to T3'), 0)):
            app = self.queue('one', queueHeld=True)
            app.thread.runs['run']['status'] = 'completed'
            app.guard = lambda *a: lambda: None

            def do(run, done):
                try:
                    done(run())
                except t3_client.T3Error as e:
                    done(e)
            app.do = do
            told = []

            def command(kind, *a, **kw):
                if kind == 'queue.resume':
                    raise error
                told.append(kind)
            app.client.command = command
            app.key('text', 'and this')
            app.key('key', 'enter')
            self.assertEqual(len(told), sent)
            self.assertEqual(app.editor.text, '' if sent else 'and this')

    def test_a_lost_answer_lets_no_message_past_the_held_ones(self):
        """Asked again, what T3 has answered is not: they may be held once more by then"""
        go, say = 'queue.resume', 'message.dispatch'
        for lost, want in ((go, [go, go, say]), (say, [go, say, say])):
            app, told = self.queue('one', queueHeld=True), []
            app.thread.runs['run']['status'] = 'completed'
            app.guard = lambda *a: lambda: None
            app.do = lambda run, done: done(self.tried(run))
            app.client.link_up = threading.Event()

            def command(kind, cid=None, **kw):
                told.append((kind, cid))
                if kind == lost and [k for k, _ in told].count(lost) == 1:
                    raise t3_client.Uncertain('no answer')
            app.client.command = command
            app.key('text', 'and this')
            app.key('key', 'enter')
            self.assertEqual([m['state'] for m in app.sending], ['unconfirmed'])
            app.on_t3('link', True)
            self.assertEqual([kind for kind, _ in told], want)
            self.assertEqual(len({cid for kind, cid in told if kind == say}), 1)
            self.assertEqual((app.sending, app.editor.text), ([], ''))

    def test_one_sent_between_two_turns_is_for_the_next(self):
        app = self.queue('one')
        app.thread.runs['run']['status'] = 'completed'
        self.assertEqual(self.sent(app, 'enter'), [True])
        self.assertEqual(len(app.eager), 1)

    def test_a_new_one_or_ctrl_enter_asks_for_a_refused_one_again(self):
        no = t3_client.T3Error('Target run r cannot be steered.')
        app, told = self.three_queued(no)
        app.thread.turnItems['tool'] = dict(id='tool', ordinal=98, type='command_execution',
                                            runId='run', status='running')
        app.key('key', 'c-enter')
        self.assertEqual([row for row, _ in told], ['q0'])
        app, told = self.three_queued(no)
        app.key('text', 'four')
        app.key('key', 'enter')
        self.assertEqual(told, [('four', '')])
        self.mids.append(list(app.eager)[-1])
        self.queued_in_t3(app, 3)
        self.assertEqual([row for row, _ in told[1:]], ['q0'])

    def test_one_that_has_gone_in_is_not_shown_as_queued(self):
        app, _ = self.three_queued(t3_client.T3Error('Queued run q0 is not queued.'))
        self.assertEqual(self.waiting(app), ['❯ one', '❯ two', '❯ three'])

    def stopped_with(self, lost, *keys, **status):
        """Messages the turn was given, then these keys. What is told once T3 says where each
        ended up, and what the transcript is asked for"""
        app, told, asked = self.running(), [], []
        app.thread.runs['run'].update(startedAt=(datetime.now(timezone.utc) - timedelta(
            seconds=9)).isoformat())
        app.thread.turnItems = {'said': dict(id='said', ordinal=1, type='assistant_message',
                                             runId='run')}
        for n, text in enumerate(status):
            who = 'agent' if text == 'agent' else 'user'
            app.thread.messages[text] = dict(id=text, text=text, createdBy=who, ordinal=n)
            app.thread.turnItems[text] = dict(id=text, ordinal=9 - n, type='user_message',
                                              runId='run', messageId=text, status='pending',
                                              inputIntent='steer')
        app.eager = dict.fromkeys(status)
        for kind, value in keys:
            app.key(kind, value)
        self.assertEqual(app.stopping, 'run')
        app.do = lambda run, done: done(run())
        app.list_do = app.do
        app.client.command = lambda kind, *a, **kw: told.append(kind)

        def unread(sid, given, *_):
            asked.append((sid, [text for text, since in given]))
            return [text for text, _ in given if text in lost]

        def event(kind, row):
            app.on_t3(app.stream(app.thread), dict(
                kind='event', sequence=app.thread.sequence + 1,
                event=dict(type=kind, payload=dict(row))))
        with patch('t3_link.unread', unread):
            event('run.updated', dict(app.thread.runs['run'], status='interrupted'))
            self.assertEqual((told, asked, app.editor.text), ([], [], ''), 'before T3 has said')
            for text, at in status.items():
                event('turn-item.updated', dict(app.thread.turnItems[text], status=at))
        self.assertEqual(told, [], 'it was sent again')
        self.assertIsNone(app.stopped)
        return app, asked

    def t3_has(self, app, slow=0, answer=None, **more):
        """Two that wait, the second not on the screen yet. T3 lets go of one some looks after
        it was asked to move it up"""
        told, asked, runs, thread = [], {}, app.thread.runs, app.thread.thread
        kept = dict(runs)
        del runs['q1']

        def projection(tid):
            for q in [q for q, looks in asked.items() if looks == 0]:
                kept.pop(q, None)
            asked.update({q: looks - 1 for q, looks in asked.items()})
            return dict(kind='snapshot', snapshotSequence=1, projection=dict(
                thread=dict(thread, id=tid), runs=list(kept.values()), **more))

        def command(kind, threadId, queuedRunId, targetRunId):
            self.assertFalse([q for q in asked if q in kept], 'one before it is still there')
            told.append(queuedRunId)
            asked[queuedRunId] = slow
            if answer and len(told) == 1:
                raise t3_client.T3Error(answer)
        app.eager = dict.fromkeys(('m0', 'm1'))
        app.client.projection, app.client.command = projection, command
        threading.Thread(target=app.work, args=(app.jobs,), daemon=True).start()
        return told

    def test_closing_waits_for_what_was_just_sent_but_not_for_long(self):
        ask = dict(id='r', kind='user-input', status='pending', createdAt='2026-12-24')
        for busy, slow, answer, more, moved in (
                (.05, 0, None, {}, ['q0', 'q1']), (.05, 3, None, {}, ['q0', 'q1']),
                (.05, 1000, None, {}, ['q0']), (30, 0, None, {}, []),
                (0, 0, None, dict(runtimeRequests=[ask]), []),
                (0, 0, 'Queued run q0 is not queued.', {}, ['q0', 'q1']),
                (0, 0, 'Target run r cannot be steered.', {}, ['q0'])):
            app = self.queue('one', 'two')
            told = self.t3_has(app, slow, answer, **more)
            app.do(lambda busy=busy: time.sleep(busy))
            began = time.monotonic()
            app.finish()
            self.assertLess(time.monotonic() - began, 1.5)
            self.assertEqual(told, moved, (busy, slow, answer))

    def test_back_in_a_thread_a_new_one_does_not_pass_those_it_was_left_with(self):
        app = self.queue('one', 'two')
        tid, second = app.thread.id, app.thread.runs['q1']
        told, sent = self.t3_has(app, 1000), []
        app.thread.runs['q1'] = second
        app.client.data[tid].update(runs=list(app.thread.runs.values()),
                                    messages=list(app.thread.messages.values()))
        app.open(demo_id('codex'))
        self.process(app)
        while not told:
            time.sleep(.01)
        app.guard = lambda *a: lambda: None
        app.do = lambda run, done=lambda r: None: done(self.tried(run))
        app.client.command = lambda kind, *a, **kw: sent.append(
            (kind, kw.get('text') or kw.get('queuedRunId'), kw.get('deliveryIntent')))
        app.open(tid)
        self.process(app)
        app.key('text', 'three')
        app.key('key', 'enter')
        self.assertIn(('message.dispatch', 'three', None), sent)
        self.assertEqual(list(app.eager)[:2], ['m0', 'm1'])

    def test_a_thread_that_is_left_gets_them_in_order_too(self):
        for back in (False, True):
            app = self.queue('one', 'two')
            told, t = self.t3_has(app, 20 if back else 3), app.thread
            unsubscribe = app.client.unsubscribe
            app.client.unsubscribe = lambda name: (time.sleep(.05), unsubscribe(name))
            app.leave()
            if back:  # the window does it itself again
                while not told:
                    time.sleep(.01)
                app.thread = t
            end = time.monotonic() + (1 if back else 10)
            while len(told) < 2 and time.monotonic() < end:
                time.sleep(.01)
            self.assertEqual(told, ['q0'] if back else ['q0', 'q1'])

    def test_what_was_not_read_when_the_turn_stopped(self):
        given = dict(two='cancelled', read='completed', one='cancelled', agent='cancelled')
        for keys in ([('key', 'esc')], [('text', 'now'), ('key', 'c-enter')]):
            for lost, box in ((('one', 'two'), 'one\ntwo'), (('two',), 'two'), ((), '')):
                app, asked = self.stopped_with(lost, *keys, **given)
                self.assertEqual(app.editor.text, box, (keys, lost))
                self.assertEqual([texts for _, texts in asked], [['one', 'two']])
                self.assertEqual('\n'.join(self.plain(app)).count('Not answered: the turn was'), 3)
            _, asked = self.stopped_with((), *keys, one='completed')
            self.assertEqual(asked, [])

    def test_what_a_stopped_turn_may_not_have_read(self):
        """One T3 has queued again still comes. Its own message is asked for only if the agent
        did nothing, as it may be far up the transcript"""
        app = self.running()
        run, at = app.thread.runs['run'], '2026-12-24T05:00:00Z'
        items = app.thread.turnItems = {}
        run.update(status='interrupted', startedAt=at, userMessageId='own')
        for mid in ('own', 'one'):
            app.thread.messages[mid] = dict(id=mid, text=mid, createdBy='user', createdAt=at)
        items['one'] = dict(id='one', ordinal=99, type='user_message', runId='run',
                            messageId='one', status='cancelled', inputIntent='steer')
        since = epoch(at)
        self.assertEqual(app.unsure(run), [('own', since), ('one', since)])
        self.assertEqual(app.unsure(dict(run, startedAt=None)), [('own', None), ('one', None)])
        app.thread.messages['own']['text'] = '/compact'
        self.assertEqual(app.unsure(run), [('one', since)])
        app.thread.messages['own']['text'] = 'own'
        items['said'] = dict(id='said', ordinal=98, type='assistant_message', runId='run')
        self.assertEqual(app.unsure(run), [('one', since)])
        app.thread.runs['q'] = dict(id='q', ordinal=9, status='queued', userMessageId='one')
        self.assertEqual(app.unsure(run), [])

    def test_the_first_message_of_a_new_thread_counts_as_unread(self):
        app = self.running()
        run = app.thread.runs['run']
        run.update(status='interrupted', startedAt=None, userMessageId='own')
        app.thread.messages['own'] = dict(id='own', text='own', createdBy='user')
        app.thread.turnItems = {
            'w': dict(id='w', ordinal=1, type='command_execution', runId='run',
                      title='Workspace ready', status='completed'),
            'h': dict(id='h', ordinal=2, type='handoff', runId='run', title='Recovered context')}
        self.assertEqual(app.unsure(run), [('own', None)])
        run['startedAt'] = '2026-12-24T05:00:00Z'
        self.assertEqual([text for text, _ in app.unsure(run)], ['own'])

    def test_the_transcript_is_that_of_the_turn_that_stopped(self):
        """The next turn may have begun by then, on another account. Only Claude keeps one"""
        for driver, want in (('claudeAgent', ('old', ['own'])), ('codex', None)):
            app, asked = self.running(), []
            for n, sid in enumerate(('old', 'new')):
                app.thread.providerThreads[sid] = dict(
                    id=sid, driver=driver, nativeThreadRef=dict(nativeId=sid))
            run = dict(id='was', ordinal=8, status='interrupted', userMessageId='own',
                       providerThreadId='old', startedAt='2026-12-24T05:00:00Z')
            app.thread.runs.update(was=run, next=dict(run, id='next', ordinal=9, status='running',
                                                      providerThreadId='new', userMessageId='x'))
            app.thread.messages['own'] = dict(id='own', text='own', createdBy='user')
            app.list_do = lambda run, done: done(run())
            with patch('t3_link.unread', lambda sid, given: asked.append(
                    (sid, [text for text, _ in given])) or ['own']):
                app.after_stop(run)
            self.assertEqual(asked, [want] if want else [], driver)
            self.assertEqual(app.editor.text, 'own' if want else '')

    def test_not_read_in_a_thread_left_by_then(self):
        """Its box is another thread's now. Up finds the message there"""
        app = self.running()

        def unread(sid, given):
            app.thread = Mock(id='other')
            return ['one']
        app.thread.runs['run'].update(status='interrupted', startedAt=None, userMessageId='one')
        app.thread.messages['one'] = dict(id='one', text='one', createdBy='user')
        app.list_do = lambda run, done: done(run())
        app.give_back = Mock()
        with patch('t3_link.unread', unread):
            app.after_stop(app.thread.runs['run'])
        app.give_back.assert_not_called()

    def test_t3s_advice_to_send_it_again_is_not_shown(self):
        app = self.running()
        notice = dict(id='n', ordinal=99, type='system_notice', runId='run', status='completed')
        for title, shown in (('Steer delivery not confirmed', False), ('Something else', True)):
            app.thread.turnItems['n'] = dict(notice, title=title, message='Resend it if needed')
            app.thread.timeline = None
            self.assertEqual('Resend it if needed' in '\n'.join(self.plain(app)), shown)

    def test_claudes_transcript_says_what_it_read(self):
        at = '2026-12-24T05:00:00.500Z'
        since = epoch(at)
        with tempfile.TemporaryDirectory() as d, patch('t3_link.CC', Path(d)):
            path = Path(d)/'projects/p/sid.jsonl'
            asked = [('do it', since), ('never', None)]
            self.assertEqual(t3_link.unread('sid', asked, 0), ['do it', 'never'])
            path.parent.mkdir(parents=True)
            for kind, said, when, read in (
                    ('user', 'do it', at, True), ('user', 'do it', '2026-12-24T05:00:00Z', False),
                    ('user', 'before\n  do it \nafter', at, True), ('user', 'do it not', at, False),
                    ('user', [dict(type='text', text='do it')], at, True),
                    ('user', [dict(type='tool_result', content='do it')], at, False),
                    ('queued_command', 'do it', at, True), ('queue-operation', 'do it', at, False)):
                row = dict(type=kind, timestamp=when, content=said, message=dict(content=said))
                if kind == 'queued_command':
                    row = dict(type='attachment', timestamp=when, attachment=dict(type=kind, prompt=said))
                path.write_text('not json "user"\n' + json.dumps(row) + '\n')
                self.assertEqual(t3_link.unread('sid', asked, 0),
                                 ['never'] if read else ['do it', 'never'], (kind, said, when))
            path.write_text('')
            threading.Timer(.2, lambda: path.write_text(json.dumps(dict(
                type='user', timestamp=at, message=dict(content='do it'))))).start()
            self.assertEqual(t3_link.unread('sid', asked[:1]), [])

    def test_what_is_typed_right_after_a_stop_keeps_its_order(self):
        """Not into the turn T3 is about to end, but into the one that comes then"""
        now = datetime.now(timezone.utc)
        for source, ago, status, waits in (('provider', 1, 'interrupted', True),
                                           ('provider', 60, 'interrupted', False),
                                           ('provider', 1, 'completed', False),
                                           ('web', 1, 'interrupted', False)):
            app, told = self.running(), []
            app.thread.runs['run'].update(status=status, completedAt=(
                now - timedelta(seconds=ago)).isoformat())
            app.thread.runs['left'] = dict(id='left', ordinal=8, status='running',
                                           userMessageId='l', startedAt=now.isoformat())
            app.thread.messages['l'] = dict(id='l', text='Background task completed.',
                                            createdBy='agent', creationSource=source)
            app.guard = lambda *a: lambda: None
            app.do = lambda run, done: done(self.tried(run))
            app.client.command = lambda kind, *a, **kw: told.append(
                (kind, kw.get('text') or kw.get('targetRunId'), kw.get('deliveryIntent')))
            for text, key in (('one', 'enter'), ('two', 'c-enter')):
                app.key('text', text)
                app.key('key', key)
            given = [t for t in told if t[0] == 'message.dispatch']
            self.assertEqual(given[0], ('message.dispatch', 'one', None if waits else 'auto'))
            self.assertEqual('run.interrupt' in [t[0] for t in told], False)
            for n, mid in enumerate(list(app.eager)):
                app.thread.runs[mid] = dict(id=mid, ordinal=9 + n, status='queued', queuePosition=n,
                                            userMessageId=mid)
            del told[:]
            app.hurry()
            self.assertEqual(bool(told), not waits, (source, ago, status))
            app.thread.runs['left']['status'] = 'completed'
            first, second = app.eager
            app.thread.runs[first]['status'] = 'starting'
            del told[:]
            app.hurry()
            self.assertEqual(told, [('queued-message.promote-to-steer', first, None)])
        for ago, intent in (1, None), (60, 'auto'):
            app = self.running()  # Claude's own turn does not show yet
            app.thread.runs['run'].update(status='interrupted', completedAt=(
                now - timedelta(seconds=ago)).isoformat())
            self.assertEqual([t[2] for t in self.asked(app, 'one', 'two')], [None, intent])

    def test_a_cold_session_is_woken_by_alt_q_only_when_asked_twice(self):
        app, told = self.queue('one', app=self.app(), queueHeld=True), []
        app.do = lambda run, done: done(self.tried(run))
        app.client.command = lambda kind, **kw: told.append(kind)
        cold = t3_safety.Refused('cold', 'cold')
        app.guard = lambda allow_cold=False: Mock(side_effect=None if allow_cold else cold)
        app.key('key', 'm-q')
        self.assertEqual(told, [])
        self.assertIn('alt-q again to send', '\n'.join(self.plain(app)))
        app.wake = app.thread.id, time.time() - 1
        app.key('key', 'm-q')
        self.assertEqual(told, [], 'long after')
        app.wake = 'another', time.time() + 8
        app.key('key', 'm-q')
        self.assertEqual(told, [], 'asked for another thread')
        later(app)
        app.key('key', 'm-q')
        self.assertEqual(told, ['queue.resume'])
        app.guard = lambda allow_cold=False: Mock(side_effect=t3_safety.Refused('hold', 'on hold'))
        app.key('key', 'm-q')
        self.assertEqual(told, ['queue.resume'])
        self.assertIn('not resumed: on hold', '\n'.join(self.plain(app)))

    def test_a_key_held_down_is_no_second_press(self):
        cold = t3_safety.Refused('cold', 'cold')
        for key, sent in ('m-q', 'queue.resume'), ('enter', 'message.dispatch'):
            for wait in 0, .3, .7:  # until the window knows it is cold
                app, told, clock = self.app(), [], [100]
                if key == 'm-q':
                    self.queue('one', app=app, queueHeld=True)
                jobs = []
                app.do = lambda run, done: jobs.append((clock[0], run, done))
                app.client.command = lambda kind, *a, **kw: told.append(kind)
                app.guard = lambda allow_cold=False: Mock(side_effect=None if allow_cold else cold)
                app.key('text', 'hi' if key == 'enter' else '')

                def until(end):
                    clock[0] = end
                    while jobs and jobs[0][0] + wait <= end:
                        _, run, done = jobs.pop(0)
                        done(self.tried(run))
                with patch.object(t3_ui.time, 'monotonic', lambda: clock[0]):
                    app.key('key', key)
                    for n in range(60):  # as Windows does: .5s, then 30 a second
                        until(100.5 + n * .033 + .4 * (n > 40))  # and the window hangs once
                        app.key('key', key)
                    until(104)
                    self.assertEqual(told, [], (key, wait))
                    self.assertIn('again to send', '\n'.join(self.plain(app)))
                    app.key('key', key)
                    until(105)
                    self.assertEqual(told, [sent], (key, wait))

    def test_a_stopping_turn_is_given_nothing(self):
        app = self.running()
        app.stopping = 'run'
        self.assertEqual(self.asked(app, 'one'), [('message.dispatch', 'one', None)])

    def asked(self, app, *texts):
        """What T3 is asked as these are typed. It then has each in its queue"""
        told = []

        def command(kind, *a, **kw):
            mid = kw.get('messageId')
            told.append((kind, kw.get('text') or kw.get('queuedRunId'), kw.get('deliveryIntent')))
            if mid:
                n = len(app.thread.runs)
                app.thread.runs[kw['text']] = dict(id=kw['text'], ordinal=50 + n, queuePosition=n,
                                                   status='queued', userMessageId=mid)
                app.thread.messages[mid] = dict(id=mid, text=kw['text'], createdBy='user')
        app.guard = lambda *a: lambda: None
        app.do = lambda run, done: done(self.tried(run))
        app.client.command = command
        for text in texts:
            app.key('text', text)
            app.key('key', 'enter')
        return told

    def test_what_had_to_wait_is_not_passed_by_the_next(self):
        up = 'queued-message.promote-to-steer'
        app = self.running()
        app.thread.runtimeRequests = {'r': dict(id='r', kind='approval', status='pending',
                                                createdAt='2026-12-24T08:00:00Z')}
        self.assertEqual(self.asked(app, 'one'), [('message.dispatch', 'one', None)])
        self.assertIn('Queued · sent after this turn', app.waiting_rows(80)[-1])
        app.thread.runtimeRequests['r']['status'] = 'resolved'
        told = self.asked(app)
        app.hurry()
        self.assertEqual(told, [], 'the next question would take it for its answer')
        self.assertEqual(self.asked(app, 'two'), [('message.dispatch', 'two', None)])
        for text in 'one', 'two':
            told = self.asked(app)
            app.hurry()
            self.assertEqual(told, [(up, text, None)])
            app.thread.runs[text]['status'] = 'cancelled'
        self.assertEqual(self.asked(app, 'three'), [('message.dispatch', 'three', 'auto')])

        app = self.running()
        app.stopping = 'run'
        self.assertEqual([t[2] for t in self.asked(app, 'one', 'two')], [None] * 2)
        app.stopping = None
        app.thread.runs['run']['status'] = 'interrupted'
        app.thread.runs['one']['status'] = 'running'
        self.assertEqual(self.asked(app, 'three'), [('message.dispatch', 'three', None)])
        told = self.asked(app)
        app.hurry()
        self.assertEqual(told, [(up, 'two', None)])

    def test_tab_sends_nothing_when_no_turn_runs(self):
        self.assertEqual(self.sent(self.app(), 'tab'), [])

    def test_what_the_turn_was_given_is_not_still_to_come(self):
        app = self.running()
        self.sent(app, 'enter')
        mid = app.sending[0]['mid']
        self.assertEqual(app.coming(), {mid})
        for intent, left in (('queued_turn', {mid}), ('steer', set())):
            app.thread.turnItems['i'] = dict(id='i', ordinal=99, type='user_message',
                                             messageId=mid, inputIntent=intent, text='turn left')
            self.assertEqual(app.coming(), left)

    def up(self, app, refuse=()):
        """What T3 was asked to let go of"""
        asked = []

        def command(kind, command_id, threadId, runId):
            asked.append(runId)
            if runId in refuse:
                raise t3_client.T3Error('it has started')
            del app.thread.runs[runId]
        app.client.command = command
        app.key('key', 'up')
        while not app.jobs.empty():
            run, done = app.jobs.get()
            done(run())
        return asked

    def test_up_takes_back_all_that_is_queued(self):
        app = self.queue('first', '/compact', 'two\nlines')
        self.assertEqual(self.up(app), ['q2', 'q1', 'q0'])
        self.assertEqual(app.editor.text, 'first\n/compact\ntwo\nlines')
        self.assertIn('taken out of the queue · enter sends it · tab queues it again',
                      app.footer(90))
        app.key('key', 'tab')
        self.assertEqual([(m['text'], m['now']) for m in app.sending],
                         [('first\n/compact\ntwo\nlines', False)])

    def test_taken_back_ahead_of_the_draft(self):
        app = self.queue('first', 'second')
        app.key('text', 'a draft')
        for _ in range(3):
            app.key('key', 'left')
        self.up(app)
        app.key('text', 'X')
        self.assertEqual(app.editor.text, 'first\nsecond\na drXaft')

    def test_up_inside_a_draft_only_moves(self):
        app = self.queue('first')
        app.key('paste', 'two\nlines')
        self.assertEqual((self.up(app), app.editor.text), ([], 'two\nlines'))
        self.assertEqual((self.up(app), app.editor.text), (['q0'], 'first\ntwo\nlines'))

    def test_what_is_not_taken_back(self):
        app = self.queue('first', 'second', '[from anna-w2] hello', 'a picture')
        app.thread.messages['m3']['attachments'] = [{'id': 'x'}]
        self.assertEqual(self.up(app, refuse=['q0']), ['q1', 'q0'])
        self.assertEqual((app.editor.text, app.notice),
                         ('second', 'not taken back: it has started'))
        self.assertEqual(sorted(app.thread.runs), ['q0', 'q2', 'q3', 'run'])

    def test_one_still_on_its_way_is_taken_back_too(self):
        from unittest.mock import patch
        app = self.queue('first')
        app.key('text', 'second')
        app.key('key', 'tab')
        while not app.jobs.empty():
            app.jobs.get()
        # T3 has it, the screen has not heard so
        known = self.queue('first', 'second').thread
        app.thread.runs = known.runs
        app.client.projection = Mock()
        with patch.object(app, 'queued_by_me', side_effect=lambda t=None: [
                (known.runs[q], known.messages[m]) for q, m in (('q0', 'm0'), ('q1', 'm1'))
                if t or q == 'q0']), patch.object(Thread, 'apply'):
            self.assertEqual(self.up(app), ['q1', 'q0'])
        self.assertEqual(app.editor.text, 'first\nsecond')

    def test_nothing_goes_wrong_while_they_come_back(self):
        app = self.queue('first')
        here = app.thread
        for key in ('up', 'up'):
            app.key('key', key)
        self.assertEqual((app.jobs.qsize(), app.editor.text), (1, ''))
        app.open(demo_id('codex'))
        self.assertIs(app.thread, here)
        _, done = app.jobs.get()
        done(t3_client.Unsent('gone'))
        self.assertEqual((app.taking, app.notice), (None, 'not taken back: gone'))

    def answered(self, app, answers):
        """The commands of the jobs there are now, with these answers: None is yes"""
        app.client.command = Mock(side_effect=answers)
        for _ in range(app.jobs.qsize()):
            run, done = app.jobs.get()
            try:
                done(run())
            except t3_client.T3Error as error:
                done(error)
        return [(call.args[1], call.kwargs['runId']) for call in app.client.command.call_args_list]

    def test_an_answer_that_was_lost_is_asked_for_again(self):
        gone, off = t3_client.Uncertain('dropped'), t3_client.Unsent('not connected')
        no = t3_client.T3Error('it has started')
        for answers, box in (([[None, gone], [off], [None]], 'first\nsecond'),
                             ([[gone], [None, None]], 'first\nsecond'),
                             ([[None, gone], [no]], 'second'), ([[gone], [no, no]], '')):
            app = self.queue('first', 'second')
            app.client.link_up = Mock(is_set=lambda: False)
            app.key('key', 'up')
            asked = []
            for n, answer in enumerate(answers):
                asked += self.answered(app, answer)
                if n < len(answers) - 1:
                    # In no box yet, so it has to be on disk, and up asks nothing twice
                    self.assertEqual([q['text'] for q in app.record()['taking']], ['first', 'second'])
                    app.key('key', 'up')
                    self.assertEqual((app.editor.text, app.jobs.qsize()), ('', 0))
                    app.on_t3('link', True)
                    self.assertEqual(app.jobs.qsize(), 1)
            self.assertEqual((app.editor.text, app.record()['taking']), (box, []))
            # A command with an id of its own for each message, whatever T3 was asked again
            self.assertEqual(len(set(asked)), 2)
            self.assertEqual({run for _, run in asked}, {'q0', 'q1'})

    def test_a_thread_can_be_left_while_t3_is_away(self):
        app = self.queue('first')
        app.client.link_up = Mock(is_set=lambda: False)
        app.key('key', 'up')
        app.open(demo_id('codex'))
        self.assertIn('Still taking back', app.notice)
        self.answered(app, [t3_client.Uncertain('dropped')])
        t = app.thread
        app.leave()
        self.assertEqual(self.reopened(app, t, q0='cancelled').editor.text, 'first')

    def reopened(self, app, t, **runs):
        """A new window on what the last one saved, with the turns as T3 has them by then"""
        record = json.loads(app.drafts.path.read_text())
        app.drafts.close()
        for run, status in runs.items():
            t.runs[run]['status'] = status
        again = self.app()
        again.put_up(t, again.drafts, record)
        again.settle()
        return again

    def test_nothing_is_lost_when_the_window_ends_in_the_middle(self):
        # Ctrl-d, a kill, and /new, which leaves the thread
        for end in (lambda app: app.key('key', 'c-d'), lambda app: None, lambda app: app.leave()):
            for runs, box in ((dict(q0='cancelled', q1='cancelled'), 'first\nsecond\nx'),
                              (dict(q1='cancelled'), 'second\nx'), ({}, 'x'),
                              (dict(q0='running', q1='cancelled'), 'second\nx')):
                app = self.queue('first', 'second')
                app.editor.set('x')
                app.save()
                app.editor.set('')
                app.key('text', 'x')
                app.key('key', 'up')
                # On disk before T3 is asked anything
                self.assertEqual(app.jobs.qsize(), 1)
                t = app.thread
                end(app)
                self.assertEqual(self.reopened(app, t, **runs).editor.text, box)

    def test_one_given_to_the_turn_meanwhile_does_not_come_back(self):
        app = self.queue('first')
        app.key('key', 'up')
        app.thread.turnItems['s'] = dict(id='s', type='user_message', messageId='m0',
                                         inputIntent='steer', ordinal=99, status='completed')
        self.assertEqual(self.reopened(app, app.thread, q0='cancelled').editor.text, '')

    def test_esc_stops_the_turn_with_what_was_taken_back(self):
        app = self.queue('first')
        self.up(app)
        app.key('key', 'esc')
        self.assertEqual((app.editor.text, app.stopping, app.sending), ('first', 'run', []))

    def test_with_the_turn_over_enter_sends_it(self):
        app = self.queue('first')
        self.up(app)
        app.thread.runs['run']['status'] = 'completed'
        self.assertEqual(app.footer(90).count('tab queues'), 0)
        self.assertIn('taken out of the queue · enter sends it', app.footer(90))


class Waiting(Busy):
    """The rows of what is queued, as Claude Code has them"""

    def rows(self, app, h=35, w=100):
        """Those between the talk and the line of the turn that runs"""
        app.size = h, w
        return [ANSI.sub('', row).rstrip() for row in app.waiting_rows(w)]

    def test_as_sent_messages_and_one_line_for_all(self):
        app = self.queue('first', 'line a\nline b')
        self.assertEqual(self.rows(app), ['❯ first', '❯ line a', '  line b',
                                          '  ⎿  Queued · ctrl-enter to send now'])
        screen = self.plain(app)
        at = next(i for i, row in enumerate(screen) if '⎿  Queued' in row)
        self.assertIn('Working', screen[at + 1])
        self.assertIn('❯ Press up to edit queued messages', '\n'.join(screen))
        app.key('text', 'x')
        self.assertNotIn('Press up', '\n'.join(self.plain(app)))

    def test_grey_until_it_is_read(self):
        app = self.queue('first')
        app.size = 35, 100
        self.assertIn(t3_ui.USER_BG, app.waiting_rows(100)[0])
        self.assertNotIn(t3_ui.TEXT, app.waiting_rows(100)[0])

    def test_when_it_will_go(self):
        app = self.queue('/compact')
        self.assertEqual(self.rows(app)[-1], '  ⎿  Queued · sent after this turn')
        app = self.queue('first')
        app.stopping = 'run'
        self.assertEqual(self.rows(app)[-1], '  ⎿  Queued · sent after this turn')
        app = self.queue('first', queueHeld=True)
        self.assertEqual(self.rows(app)[-1],
                         '  ⎿  Queue held · alt-q or a new message sends it')
        # On its way into the turn that starts: nothing to press
        app = self.queue('first')
        app.eager = {'m0': 'run'}
        self.assertEqual(self.rows(app), ['❯ first'])

    def test_one_not_confirmed(self):
        app = self.running()
        app.sending = [dict(text='first', state='sending', mid='a', cid='a'),
                       dict(text='second', state='unconfirmed', mid='b', cid='b')]
        self.assertEqual(self.rows(app),
                         ['❯ first', '❯ second', '  ⎿  Not confirmed by T3 yet'])

    def test_only_an_agents_has_nothing_to_edit(self):
        app = self.queue('[from anna-w2] hello')
        self.assertEqual(self.rows(app), ['← @anna-w2 · queued hello'])
        self.assertNotIn('Press up', '\n'.join(self.plain(app)))

    def test_many_leave_room_for_the_talk(self):
        app = self.queue(*(f'message {n} ' + 'long ' * 40 for n in range(12)))
        for h, w in ((40, 100), (24, 80), (16, 40), (10, 30)):
            rows = self.rows(app, h, w)
            self.assertEqual(len(rows), max(h // 4, 4) + 1)
            self.assertRegex(rows[-2], r'^  … \d+ more lines$')
            for row in self.plain(app, h, w):
                self.assertLessEqual(width(row), w)


class Listing(Sample):
    """The lists that open over the box"""
    HERE = dict(cwd='/home/demo/MeioSim', skills=[
        dict(name='deploy', description='Ship\n it', enabled=True),
        dict(name='hidden', description='x', enabled=True, userInvocable=False),
        dict(name='off', description='x', enabled=False)], slashCommands=[
            dict(name='compact', description='Shorten the talk'), dict(name='usage-limits'),
            dict(name='goal', input=dict(hint='Objective')), dict(name='model', description='T3')])

    def listing(self, tid='claude', files=('src/gear.zig', 'src/ring gear.zig', 'docs/gears/a.md',
                                           'README.md')):
        from unittest.mock import patch
        app = self.app(tid)
        folder = app.running_in()[1]
        provider = dict(instanceId='claudeAgent' if tid == 'claude' else 'codex',
                        driver='claudeAgent' if tid == 'claude' else 'codex',
                        slashCommands=[], skills=[], workspaceSnapshots=[dict(self.HERE, cwd=folder)])
        app.client.call = Mock(return_value=dict(providers=[provider]))
        got = patch('t3_lists.tracked', return_value=list(files))
        self.tracked = got.start()
        self.addCleanup(got.stop)
        app.submit = Mock(wraps=app.submit)
        return app

    def answers(self, app):
        while not app.list_jobs.empty():
            run, done = app.list_jobs.get()
            try:
                result = run()
            except Exception as error:
                result = error
            done(result)

    def type(self, app, *keys):
        for key in keys:
            app.key(*(('key', key) if key in (
                'up', 'down', 'tab', 'enter', 'esc', 'c-r', 'c-c', 'left', 'backspace', 'c-_')
                else ('text', key)))
            app.offering()
            self.answers(app)
        rows = self.plain(app)
        end = max(i for i, r in enumerate(rows) if r.startswith('───')) - 1
        end = max(i for i, r in enumerate(rows[:end]) if r.startswith('───'))
        out = []
        while re.match(r' [❯ ] \S', rows[end - 1 - len(out)]):
            out.insert(0, rows[end - 1 - len(out)].rstrip())
        return out

    def names(self, app, *keys):
        return [re.split(r'\s{2,}', row[3:])[0] for row in self.type(app, *keys)]

    def test_what_claude_code_calls_it(self):
        app = self.listing()
        app.put_in = Mock()
        done = {'/clear': lambda: app.panel['kind'] == 'new' and not app.panel['text'].text,
                '/resume': lambda: app.picker, '/diff': lambda: app.changes.called,
                '/status': lambda: app.identity is not None,
                '/tasks': lambda: 'ctrl-o has each' in app.notice}
        app.changes = Mock()
        for word, there in done.items():
            for known in False, True:  # whether T3's list has come
                app.panel, app.picker, app.identity, app.notice = None, False, None, ''
                app.changes.called = False
                app.lists = app.lists if known else {}
                app.editor.set(word)
                app.submit()
                self.assertTrue(there(), word)
                self.assertEqual(app.editor.text, '')
                self.answers(app)
        app.put_in.assert_not_called()

    def test_only_alone_and_not_one_of_the_project(self):
        app = self.listing()
        app.put_in = Mock()
        for text in '/clear up the tests', '/diff\nof what?', 'and /clear', '/clearly', 'clear':
            app.editor.set(text)
            app.submit()
            app.put_in.assert_called_once_with(text, False)
            app.put_in.reset_mock()
            self.assertIsNone(app.panel)
        app.editor.set('')
        self.assertEqual(self.names(app, '/cle'), ['/clear'])
        theirs = dict(self.HERE, slashCommands=[dict(name='clear', description='Tidy up')],
                      skills=[dict(name='diff', description='Compare', enabled=True)])
        with patch.object(self, 'HERE', theirs):
            app = self.listing()
        app.put_in = Mock()
        self.assertEqual(self.type(app, '/clear'), [' ❯ /clear  Tidy up'])
        for text in '/clear', '/diff':
            app.editor.set(text)
            app.submit()
            app.put_in.assert_called_once_with(text, False)
            app.put_in.reset_mock()

    def test_commands_ours_and_theirs(self):
        app = self.listing()
        self.assertEqual(self.names(app, '/')[:3], ['/new', '/model', '/effort'])
        for word, want in (('d', ['/detach', '/deploy', '/diff', '/id', '/mode', '/model', '/rewind']), ('comp', ['/compact']),
                           ('mod', ['/model', '/mode']), ('mode', ['/mode', '/model']),
                           ('hidden', []), ('off', []), ('usage', ['/usage']), ('home/jmu', [])):
            app.editor.set('')
            got = self.names(app, '/' + word)
            self.assertEqual(sorted(got) if word == 'd' else got,
                             sorted(want) if word == 'd' else want, word)
        app.editor.set('')
        self.assertEqual(self.type(app, '/deploy'), [' ❯ /deploy  Ship it'])
        app.editor.set('')
        self.assertEqual(self.type(app, '/goal'), [' ❯ /goal  Objective'])
        app.client.call.assert_called_once()

    def test_a_command_in_front_of_a_draft_sends_nothing(self):
        for word in ('h', 'help', 'id', 'copy', 'det', 'detach'):
            with self.subTest(word):
                app = self.listing()
                app.put_in = Mock()
                app.editor.set('my long draft')
                app.editor.at = 0
                self.type(app, '/' + word + ' ', 'left', 'enter')
                app.put_in.assert_not_called()
                self.assertIn('my long draft', app.editor.text)

    def test_enter_runs_only_what_needs_no_words(self):
        for typed, sent, box in (('/comp', ['/compact'], ''), ('/go', [], '/goal '),
                                 ('/dep', [], '/deploy '), ('/goal', ['/goal'], ''),
                                 ('/deploy', ['/deploy'], ''), ('/ma', [], '/mail '),
                                 ('/mail', [], '/mail '), ('/nothing', ['/nothing'], ''),
                                 ('/compact now', ['/compact now'], ''),
                                 ('/home/x is it', ['/home/x is it'], '')):
            app = self.listing()
            app.put_in = Mock(side_effect=lambda text, later: app.editor.set(''))
            self.type(app, typed, 'enter')
            self.assertEqual([c.args[0] for c in app.put_in.call_args_list], sent, typed)
            self.assertEqual(app.editor.text, box, typed)
        app = self.listing()
        app.key('text', '/hel')
        app.key('key', 'enter')
        self.assertTrue(app.help)

    def test_codex_skills_have_their_own_mark(self):
        app = self.listing('codex')
        self.assertEqual(self.names(app, '/dep'), ['$deploy'])
        self.type(app, 'tab')
        self.assertEqual(app.editor.text, '$deploy ')
        app.editor.set('')
        self.type(app, '/deploy', 'enter')
        self.assertEqual(app.editor.text, '$deploy ')

    def test_choosing_closing_and_undoing(self):
        app = self.listing()
        self.type(app, '/mod', 'down', 'tab')
        self.assertEqual(app.editor.text, '/mode ')
        app.editor.undo()
        self.assertEqual(app.editor.text, '/mod')
        self.assertTrue(self.type(app, 'esc') == [] and app.editor.text == '/mod')
        self.assertEqual(self.type(app, 'e'), [])
        self.type(app, *['backspace'] * 5)
        self.assertTrue(self.type(app, '/'))
        # Only the word at the cursor, and not in the middle of one
        app.editor.set('/mode')
        self.assertEqual(self.type(app, 'left'), [])

    def test_t3_not_answering_leaves_ours(self):
        app = self.listing()
        app.client.call.side_effect = t3_client.T3Error('no')
        self.assertIn('/new', self.names(app, '/'))
        self.assertEqual(self.names(app, 'mod'), ['/model', '/mode'])
        app.client.call.assert_called_once()

    def test_the_mark_stays_on_its_command_when_more_come_in(self):
        app = self.listing()
        app.client.call.return_value['providers'][0]['workspaceSnapshots'][0][
            'slashCommands'] = [dict(name=n, description='x') for n in ('export', 'eject')]
        app.key('text', '/e')
        app.offering()
        app.key('key', 'down')
        marked = app.offering()[app.at_offer]['name']
        self.answers(app)
        self.assertIn('export', [r['name'] for r in app.offering()])
        self.assertEqual(app.offering()[app.at_offer]['name'], marked)
        # Another word starts at the top again
        app.key('text', 'x')
        self.assertEqual((app.offering()[0]['name'], app.at_offer), ('export', 0))

    def test_a_list_still_being_made_is_asked_for_again(self):
        from unittest.mock import patch
        app = self.listing()
        app.client.call.return_value['providers'][0]['workspaceSnapshots'][0][
            'slashCommandsPending'] = True
        with patch('t3_lists.time.monotonic', return_value=1000) as now:
            self.type(app, '/')
            self.assertEqual(app.client.call.call_count, 1)
            now.return_value = 1003
            self.type(app, 'c')
            self.assertEqual(app.client.call.call_count, 2)

    def test_files_in_a_message(self):
        app = self.listing()
        self.assertEqual(self.names(app, 'look at @'), [])
        self.assertEqual(self.names(app, 'gear'),
                         ['src/gear.zig', 'src/ring gear.zig', 'docs/gears/a.md'])
        self.type(app, 'enter')
        self.assertEqual(app.editor.text, 'look at @src/gear.zig ')
        app.submit.assert_not_called()
        self.type(app, 'and @ring', 'tab')
        self.assertEqual(app.editor.text, 'look at @src/gear.zig and @"src/ring gear.zig" ')
        self.assertEqual(self.names(app, 'me@gear'), [])
        app.editor.set('')
        self.type(app, 'ping @nobody', 'enter')
        app.submit.assert_called_once()

    def test_files_beside_agents(self):
        app = self.listing()
        app.client.recipients = lambda shell, tid: [dict(
            name='Gear search', target='t3:x', on='t3', kind='t3', host='pc', where='', state='idle',
            seen=0)]
        app.key('text', '@')
        run, done = app.mail_jobs.get()
        done(run())
        self.type(app, 'gear')
        self.answers(app)
        text = '\n'.join(self.plain(app))
        self.assertLess(text.index('gear-search  '), text.index('src/gear.zig'))
        self.type(app, 'down', 'enter')
        self.assertEqual((app.editor.text, app.addressing, app.recipient),
                         ('@src/gear.zig ', None, None))
        app.editor.set('')
        app.key('text', '@')
        run, done = app.mail_jobs.get()
        done(run())
        for ch in '@src/foo.py fix it'[1:]:
            app.key('text', ch)
        self.assertEqual((app.editor.text, app.addressing), ('@src/foo.py fix it', None))
        # All of it typed before the agents are known
        app.editor.set('')
        for ch in '@src/foo.py fix it':
            app.key('text', ch)
        self.assertIsNotNone(app.addressing)
        run, done = app.mail_jobs.get()
        done(run())
        self.assertEqual((app.editor.text, app.addressing), ('@src/foo.py fix it', None))

    def test_history_search(self):
        app = self.listing()
        app.editor.set('')
        app.sent = lambda: ['fix the Gears', 'one\ntwo gears', 'stop', 'fix the Gears']
        app.editor.set('my draft')
        self.assertEqual(self.names(app, 'c-r'), ['fix the Gears', 'stop', 'one two gears'])
        self.assertEqual(self.names(app, 'GEAR'), ['fix the Gears', 'one two gears'])
        self.type(app, 'c-r', 'enter')
        self.assertEqual(app.editor.text, 'one\ntwo gears')
        app.submit.assert_not_called()
        self.assertIn('my draft', [text for _, text in app.cleared])
        app.editor.set('kept')
        self.type(app, 'c-r', 'nothing like it')
        self.assertIn('No matches', '\n'.join(self.plain(app)))
        self.type(app, 'enter')
        self.assertEqual((app.editor.text, app.search), ('kept', None))
        self.type(app, 'c-r', 'esc')
        self.assertEqual((app.editor.text, app.search), ('kept', None))
        app.sent = lambda: []
        app.cleared = []
        self.type(app, 'c-r')
        self.assertIsNone(app.search)
        self.assertIn('Nothing was sent', app.footer(80))

    def in_new(self, tid='claude', project=None):
        app = self.listing(tid)
        app.start = Mock()
        app.recipient = dict(name='x', target='t3:x', on='t3', kind='t3', host=None, mid='m')
        app.open_new(dict(app.settings(), project=project or app.settings()['project'],
                          folder='/demo/MeioSim'), app.client.models())
        return app

    def test_commands_in_the_box_of_a_new_thread(self):
        app = self.in_new()
        got = self.names(app, '/')
        self.assertEqual(got[:3], ['/project', '/model', '/effort'])
        self.assertNotIn('/new', got)
        self.assertEqual(app.client.call.call_args.args[1]['cwd'], '/demo/MeioSim')
        # Half a word starts nothing, the whole one does
        self.assertEqual(self.names(app, 'comp'), ['/compact'])
        app.key('key', 'enter')
        self.assertEqual(app.panel['text'].text, '/compact ')
        app.start.assert_not_called()
        app.key('key', 'enter')
        app.start.assert_called_once()
        # Tab goes round the settings when no list is open
        app.key('key', 'tab')
        self.assertTrue(app.panel['field'])

    def test_settings_from_the_box_of_a_new_thread(self):
        app = self.in_new()
        self.type(app, '/model', 'enter')
        self.assertEqual((app.panel['field'], app.panel['text'].text), ('model', ''))
        self.assertIn('choose', app.panel_rows(120, 35)[0])
        self.assertEqual(app.offering(), [])
        app.start.assert_not_called()

    def test_files_in_the_box_of_a_new_thread(self):
        app = self.in_new()
        self.type(app, 'read @gear', 'tab')
        self.assertEqual(app.panel['text'].text, 'read @src/gear.zig ')
        self.tracked.assert_called_with('/demo/MeioSim')
        # Esc closes the list, and only the next one the box
        self.type(app, '@ring', 'esc')
        self.assertTrue(app.panel)
        app.key('key', 'esc')
        self.assertIsNone(app.panel)

    def test_each_box_has_its_own_closed_list(self):
        app = self.listing()
        self.type(app, '/m', 'esc')
        self.assertEqual(app.offering(), [])
        app.open_new(dict(app.settings(), folder=''), app.client.models())
        self.assertTrue(self.type(app, '/m'))

    def test_the_new_box_over_no_thread(self):
        app = self.in_new()
        app.thread = app.recipient = None
        for h, w in ((35, 120), (12, 40), (8, 20), (6, 12)):
            app.panel['text'].set('')
            app.key('text', '/')
            app.offering()
            self.answers(app)
            rows = self.plain(app, h, w)
            self.assertLessEqual(len(rows), h)
            self.assertTrue(0 <= app.cursor[0] < h and app.cursor[1] < w, (h, w))
            self.assertIn('❯ /pro', '\n'.join(rows))
        self.assertIn('/project', '\n'.join(self.plain(app)))

    def test_the_lists_fit(self):
        for keys in (['/'], ['a @g'], ['c-r'], ['c-r', 'zz']):
            app = self.listing(files=['x' * 200 + 'g', 'g'])
            app.sent = lambda: ['word ' * 60, '指輪 ' * 60]
            self.type(app, *keys)
            for h, w in ((35, 120), (12, 40), (8, 20), (6, 12)):
                self.plain(app, h, w)
                rows = app.search_rows(w, h) + app.search_box(w)[0] if app.search else \
                    app.offer_rows(w, h)
                self.assertTrue(rows and all(width(r) <= w for r in rows), (keys, h, w))
                self.assertTrue(0 <= app.cursor[0] < h and app.cursor[1] < w, (keys, h, w))

    def test_a_big_repository_is_quick(self):
        from t3_lists import closest
        paths = [f'src/{n % 97}/deep/file_{n}.py' for n in range(100_000)]
        start = time.perf_counter()
        self.assertEqual(closest(paths, 'file_777')[0], 'src/1/deep/file_777.py')
        self.assertLess(time.perf_counter() - start, 0.5)


class Found(Sample):
    """What ctrl-p finds besides the listed threads"""

    def app(self, archived=(), quotes=()):
        app = super().app()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, HOME=home.name)
        env.start()
        self.addCleanup(env.stop)
        self.transfers = Path(home.name)/'.codex/fleet/transfers'
        self.transfers.mkdir(parents=True)
        self.asked, self.quotes, self.now = [], list(quotes), 100
        sample = app.client.data[demo_id('claude')]
        self.rows = [dict(sample['thread'], id=f'thread:{title}', title=title, projectId='meio',
                          archivedAt=stamp(50), latestUserMessageAt=stamp(ago), itemCount=3)
                     for title, ago in archived]
        provider = dict(id='p', driver='claudeAgent', nativeThreadRef=dict(nativeId=SID))
        for row in self.rows:
            app.client.data[row['id']] = dict(sample, thread=row, runs=[], messages=[],
                                              providerThreads=[provider])

        def call(tag, payload, timeout):
            self.asked.append((tag.split('.')[1], payload.get('query')))
            if tag.endswith('getArchivedShellSnapshot'):
                return dict(threads=self.rows, projects=[dict(id='meio', title='MeioSim')])
            return dict(matches=self.quotes)
        app.client.call = call
        return app

    def quote(self, tid, text, source='user'):
        return dict(threadId=tid, source=source, snippet=text, messageCreatedAt=stamp(100))

    def work(self, app, later=1):
        """The loop, that much later, and the worker's answers"""
        self.now += later
        app.look(self.now)
        while not app.list_jobs.empty():
            run, done = app.list_jobs.get()
            try:
                result = run()
            except Exception as error:
                result = error
            done(result)

    def pick(self, app, words):
        app.key('key', 'c-p')
        self.work(app)
        app.key('text', words)
        app.look(self.now)

    def titles(self, app):
        return [t['title'] for t in app.picks() if t]

    def test_archived_ones_come_by_name_below_the_others(self):
        app = self.app([('gear plan', 9000), ('Gear notes', 80), ('Pond', 70),
                        ('gear, never begun', 60)])
        self.rows[3]['itemCount'] = 0
        app.key('key', 'c-p')
        before = self.titles(app)
        self.work(app)
        self.assertEqual(self.titles(app), before, 'only once something is typed')
        app.key('text', 'gear')
        self.assertEqual(self.titles(app), ['Gear search', 'Gear search', 'Gear notes', 'gear plan'])
        shown = '\n'.join(self.plain(app))
        self.assertRegex(shown, r'▫ gear plan +MeioSim  archived +2h')
        app.filter.set('archived')
        self.assertEqual(self.titles(app), ['Pond', 'Gear notes', 'gear plan'])
        # One that is listed again by now is not here twice
        app.shell.threads[self.rows[2]['id']] = self.rows[2]
        app.filter.set('pond')
        self.assertEqual(self.titles(app), ['Pond'])

    def test_who_has_the_work_of_one_that_was_handed_over(self):
        app = self.app([('mill-old', 90), ('mill-old2', 80), ('Pond', 70)])
        first, second, third = (r['id'] for r in self.rows)
        for sid, source, to, state in (('a', first, second, 'accepted'),
                                       ('c', third, first, 'pending'),
                                       ('b', second, demo_id('claude'), 'accepted')):
            (self.transfers/sid).write_text(json.dumps(dict(
                state=state, thread=to, threads={sid: source}, names={sid: 'mill'})))
        (self.transfers/'d').write_text('{')
        (self.transfers/'e').write_text(json.dumps(dict(state='accepted', names={'e': 'native'})))
        self.pick(app, 'archived')
        shown = '\n'.join(self.plain(app))
        self.assertRegex(shown, r'mill-old +handed over to @gear-search')
        self.assertRegex(shown, r'mill-old2 +handed over to @gear-search')
        self.assertRegex(shown, r'Pond +MeioSim  archived')
        app.open(first)
        self.process(app)
        self.assertIn('Handed over to @gear-search, only to read', '\n'.join(self.plain(app)))
        # One whose heir is gone from T3 has the name it was handed over under
        app.shell.threads.pop(demo_id('claude'))
        self.assertEqual(app.heir(first), 'mill')

    def test_what_was_said_comes_last_and_moves_nothing(self):
        app = self.app([('gear plan', 90)])
        second, codex = demo_id('second'), demo_id('codex')
        self.quotes = [self.quote(codex, 'one more gear'),
                       self.quote(second, 'by its title already'),
                       self.quote('thread:a subagent', 'gear'),
                       self.quote(demo_id('permission'), 'the gear is ' + 'long ' * 60, 'assistant')]
        self.pick(app, 'gear')
        listed = self.titles(app)
        app.key('key', 'down')
        app.key('key', 'down')
        here = app.picks()[app.picked]
        self.work(app)
        self.assertEqual(self.titles(app)[:len(listed)], listed)
        self.assertEqual([t['id'] for t in app.picks()[len(listed):]],
                         [codex, demo_id('permission')])
        self.assertEqual(app.picks()[app.picked], here)
        shown = '\n'.join(self.plain(app))
        self.assertRegex(shown, r'“ .+  ❯ one more gear +1m')
        self.assertRegex(shown, r'“ .+  the gear is long')
        self.assertEqual(self.asked, [('getArchivedShellSnapshot', None), ('searchThreads', 'gear')])

    def test_t3_is_asked_after_a_pause_and_a_late_answer_is_not_shown(self):
        app = self.app()
        codex = demo_id('codex')
        self.quotes = [self.quote(codex, 'the zebra')]
        self.pick(app, 'ze')
        self.work(app)
        self.assertEqual(len(self.asked), 1, 'too short')
        app.key('text', 'b')
        app.look(self.now)
        app.look(self.now + .1)
        self.assertTrue(app.list_jobs.empty(), 'he may still type')
        self.assertIn('Looking in what was said…', '\n'.join(self.plain(app)))
        app.look(self.now + .2)
        run, done = app.list_jobs.get_nowait()
        app.key('text', 'ra')
        app.look(self.now + .3)
        app.look(self.now + .6)
        self.assertTrue(app.list_jobs.empty(), 'one at a time')
        done(run())
        self.assertEqual(self.titles(app), [], 'that was for other words')
        self.work(app)
        self.assertEqual([t['id'] for t in app.picks()], [codex])
        self.assertEqual([q for _, q in self.asked], [None, 'zeb', 'zebra'])
        self.work(app)
        self.assertEqual(len(self.asked), 3)

    def test_the_archive_is_there_before_what_was_said(self):
        app = self.app([('zebra plan', 90)], [self.quote(demo_id('codex'), 'the zebra')])
        app.key('key', 'c-p')
        app.key('text', 'zebra')
        self.work(app)
        self.assertEqual(self.titles(app), ['zebra plan'])
        self.work(app)
        self.assertEqual(self.titles(app)[0], 'zebra plan')
        self.assertEqual(len(self.titles(app)), 2)
        # Each opening looks at the archive again
        app.key('key', 'esc')
        self.work(app)
        self.pick(app, 'zebra')
        self.assertEqual([tag for tag, _ in self.asked].count('getArchivedShellSnapshot'), 2)

    def test_a_t3_that_knows_neither(self):
        app = self.app()
        app.client.call = Mock(side_effect=t3_client.T3Error('T3 refused without a reason'))
        self.pick(app, 'gear')
        for _ in range(4):
            self.work(app)
        self.assertEqual(self.titles(app), ['Gear search', 'Gear search'])
        self.assertEqual((app.client.call.call_count, app.notice), (2, ''))
        app.filter.set('quagga')
        self.work(app)
        self.work(app)
        self.assertIn('No thread matches', '\n'.join(self.plain(app)))
        app.filter.set('gear')
        app.key('key', 'enter')
        self.assertFalse(app.picker)

    def writes(self, app, tid):
        """An agent there does something, and T3 sorts by that"""
        app.on_t3('shell', dict(kind='thread.patched', threadId=tid,
                                patch=dict(updatedAt=stamp(-60))))

    def test_the_mark_stays_on_the_row_he_moved_to(self):
        app = self.app()
        app.key('key', 'c-p')
        app.key('key', 'down')
        here, others = app.picks()[app.picked]['id'], [t['id'] for t in app.picks()[3:]]
        for tid in others:
            self.writes(app, tid)
        marked, = [row for row in self.plain(app) if '▎' in row]
        self.assertIn(app.shell.threads[here]['title'], marked)
        self.assertEqual(app.picks()[app.picked]['id'], here)
        # Also when nothing was drawn since
        self.writes(app, others[0])
        app.key('key', 'enter')
        self.assertEqual(app.thread.id, here)

    def test_the_mark_starts_at_the_top_again(self):
        app = self.app()
        app.key('key', 'c-p')
        app.key('key', 'down')
        app.key('text', 'r')
        self.assertEqual((app.marked, app.picked), (None, 0))
        app.key('key', 'down')
        self.assertTrue(app.marked)
        app.key('key', 'c-p')
        app.key('key', 'c-p')
        self.assertEqual((app.marked, app.picked), (None, 1))
        app.key('key', 'down')
        app.picker = False
        self.work(app)
        self.assertIsNone(app.marked)

    def test_the_mark_through_a_new_answer_about_the_archive(self):
        app = self.app([('zebra old', 90)])
        self.pick(app, 'zebra')
        app.key('key', 'esc')
        self.rows.insert(0, dict(self.rows[0], id='thread:new', title='zebra new',
                                 latestUserMessageAt=stamp(5)))
        self.work(app)
        app.key('key', 'c-p')
        app.key('text', 'zebra')
        app.key('key', 'down')
        self.work(app)
        self.assertEqual(self.titles(app), ['zebra new', 'zebra old'])
        app.key('key', 'enter')
        self.assertEqual(app.thread.id, 'thread:zebra old')

    def test_a_marked_row_that_has_gone_opens_no_other(self):
        app = self.app()
        app.key('key', 'c-p')
        app.key('key', 'down')
        was, gone = app.thread.id, app.picks()[app.picked]['id']
        app.on_t3('shell', dict(kind='thread.removed', location='active', threadId=gone))
        shown = self.plain(app)
        app.key('key', 'enter')
        self.assertEqual((app.picker, app.thread.id), (True, was))
        self.assertIn('That thread has left the list', '\n'.join(self.plain(app)))
        marked, = [row for row in shown if '▎' in row]
        app.key('key', 'enter')
        self.assertFalse(app.picker)
        self.assertIn(app.shell.threads[app.thread.id]['title'], marked)

    def test_a_search_without_an_answer_says_so_and_is_asked_again(self):
        app = self.app(quotes=[self.quote(demo_id('codex'), 'the zebra')])
        works = app.client.call

        def silent(tag, *a):
            if tag.endswith('searchThreads'):
                self.asked.append(('no answer', None))
                raise t3_client.Uncertain('T3 has not answered in 5s')
            return works(tag, *a)

        def fails(words):
            app.client.call = silent
            app.filter.set('')
            app.key('text', words)
            for _ in range(4):
                self.work(app)
            self.assertEqual(self.asked.pop(), ('no answer', None))
            self.assertNotIn('no answer', [tag for tag, _ in self.asked], 'once')
            app.client.call = works
            return '\n'.join(self.plain(app))

        def found():
            self.work(app)
            self.work(app)
            self.assertEqual([t['id'] for t in app.picks()], [demo_id('codex')])
            self.assertNotIn('did not answer', '\n'.join(self.plain(app)))
        app.key('key', 'c-p')
        shown = fails('zebra')
        self.assertIn('T3 did not answer the search · any key asks again', shown)
        self.assertNotIn('No thread matches', shown)
        app.key('key', 'down')
        found()
        fails('the zebra')
        app.on_t3('link', 'lost')
        self.work(app)
        app.on_t3('link', True)
        found()
        # With names found it is said below them
        app.notice = ''
        app.client.call = silent
        app.filter.set('')
        app.key('text', 'gear')
        self.work(app)
        self.work(app)
        shown = self.plain(app)
        self.assertIn('Gear search', '\n'.join(shown))
        self.assertIn('T3 did not answer the search', '\n'.join(shown))

    def test_what_was_said_can_be_opened_though_the_archive_did_not_answer(self):
        app = self.app(quotes=[self.quote(demo_id('codex'), 'the zebra')])
        works = app.client.call

        def half(tag, *a):
            if tag.endswith('getArchivedShellSnapshot'):
                raise t3_client.Uncertain('T3 has not answered in 5s')
            return works(tag, *a)
        app.client.call = half
        self.pick(app, 'zebra')
        self.work(app)  # the archive once more
        self.work(app)
        self.assertTrue(app.no_answer and app.picks())
        app.key('key', 'enter')
        self.assertEqual((app.picker, app.thread.id), (False, demo_id('codex')))

    def test_a_late_archive_opens_nothing_once_he_has_moved(self):
        app = self.app([('Pond', 90)])
        works, app.thread, app.picker, app.missed = app.client.call, None, True, self.rows[0]['id']
        app.client.call = Mock(side_effect=t3_client.Uncertain('T3 has not answered in 5s'))
        self.work(app)
        app.client.call = works
        app.key('key', 'down')
        app.key('key', 'down')
        self.work(app)
        self.assertIsNone(app.thread)

    def test_no_answer_for_words_since_changed_is_not_said(self):
        app = self.app(quotes=[self.quote(demo_id('codex'), 'the zebra')])
        self.pick(app, 'zeb')
        app.look(self.now + 1)
        _, done = app.list_jobs.get_nowait()
        app.key('text', 'ra')
        app.look(self.now + 2)
        done(t3_client.Uncertain('T3 has not answered in 5s'))
        self.work(app, 3)
        self.assertEqual([t['id'] for t in app.picks()], [demo_id('codex')])
        self.assertNotIn('did not answer', '\n'.join(self.plain(app)))

    def test_an_archive_without_an_answer_is_asked_again(self):
        app = self.app([('Pond', 90)])
        works = app.client.call
        app.client.call = Mock(side_effect=t3_client.Unsent('not connected'))
        app.key('key', 'c-p')
        self.work(app)
        app.client.call = works
        app.key('text', 'pond')
        self.work(app)
        self.assertEqual(self.titles(app), ['Pond'])

    def test_rows_keep_their_width_and_the_word_in_sight(self):
        app = self.app([('An archived thread with quite a long title, 日本語 too', 90)])
        self.quotes = [self.quote(demo_id('codex'),
                                  'long 日本語 before it ' * 9 + 'the ZEBRA and more ' * 9)]
        self.pick(app, 'zebra')
        self.work(app)
        for size in (24, 40, 54, 55, 84):
            for t in (*app.picks(), self.rows[0]):
                row = app.found_row(t, size, True, size >= 55)
                self.assertEqual(width(row), size, ANSI.sub('', row))
        self.assertIn('ZEBRA', ANSI.sub('', app.found_row(app.picks()[0], 60, False)))

    def opened(self, title='Pond', refuse=()):
        """An archived one, open. T3 takes nothing for it before it is out"""
        app = self.app([(title, 90)])
        self.done, self.refuse = [], dict(refuse)
        tid, real = self.rows[0]['id'], app.client.command

        def command(kind, cid=None, **fields):
            self.done.append((kind, cid))
            if kind in self.refuse:
                raise self.refuse.pop(kind)
            if kind == 'thread.unarchive':
                app.client.data[tid]['thread'] = dict(self.rows[0], archivedAt=None)
                app.client.publish(tid)
            else:
                self.assertIsNone(app.client.data[tid]['thread']['archivedAt'])
                real(kind, cid, **fields)
        app.client.command = command
        self.pick(app, title)
        app.key('key', 'enter')
        self.process(app)
        self.assertEqual((app.thread.id, app.picker), (tid, False))
        del app.guard
        look = patch('t3_safety.holder', return_value=None)
        look.start()
        self.addCleanup(look.stop)
        return app

    def enter(self, app):
        app.key('key', 'enter')
        while not app.jobs.empty():
            run, done = app.jobs.get()
            try:
                result = run()
            except Exception as error:
                result = error
            done(result)
        self.process(app)

    def test_opening_an_archived_one_only_reads(self):
        app = self.opened()
        shown = self.plain(app)
        self.assertIn('● archived', shown[0])
        self.assertIn('Archived · a message goes on in it, and asks first', '\n'.join(shown))
        while not app.jobs.empty():
            app.jobs.get()[0]()
        self.assertEqual(self.done, [])

    def test_a_message_there_asks_before_it_goes_on(self):
        app = self.opened()
        app.key('text', 'go on')
        self.enter(app)
        self.assertEqual((self.done, app.editor.text), ([], 'go on'))
        self.assertIn('Enter again to unarchive and send', app.footer(100))
        self.assertNotIn('quota', app.footer(100))
        self.enter(app)
        self.assertEqual(self.done, [], 'held down')
        later(app)
        self.enter(app)
        self.assertEqual([kind for kind, _ in self.done], ['thread.unarchive', 'message.dispatch'])
        self.assertNotIn('● archived', self.plain(app)[0])

    def test_a_cold_one_is_asked_about_once(self):
        app = self.opened()
        app.thread.runs = {'r': dict(id='r', ordinal=1, status='completed', providerThreadId='p',
                                     startedAt=stamp(9000), completedAt=stamp(9000))}
        app.key('text', 'go on')
        self.enter(app)
        self.assertIn('Enter again to unarchive and send · Reloading this chat uses extra quota',
                      app.footer(100))
        later(app)
        self.enter(app)
        self.assertEqual([kind for kind, _ in self.done], ['thread.unarchive', 'message.dispatch'])

    def test_a_name_another_agent_has_by_now_is_in_the_question(self):
        app = self.opened()
        codex = demo_id('codex')
        app.shell.threads[codex] = dict(app.shell.threads[codex], title='pond')
        app.key('text', 'go on')
        self.enter(app)
        self.assertTrue(app.footer(100).endswith(
            'Enter again to unarchive and send · another agent is @pond now' + RESET))
        app.thread.runs = {'r': dict(id='r', ordinal=1, status='completed', providerThreadId='p',
                                     startedAt=stamp(9000), completedAt=stamp(9000))}
        later(app)
        self.enter(app)
        self.assertIn('unarchive and send · Uses extra quota · another agent is @pond now',
                      app.footer(90))
        later(app)
        self.enter(app)
        # Its name stays: that is his to change
        self.assertEqual([kind for kind, _ in self.done], ['thread.unarchive', 'message.dispatch'])
        self.assertEqual(app.thread.thread['title'], 'Pond')

    def test_a_name_that_a_terminal_has_counts_and_its_own_pane_does_not(self):
        app = self.opened()
        app.demo = False
        app.key('text', 'go on')
        with patch('t3_setup.live_names', side_effect=lambda but=None: {'pond'} - {
                but == SID and 'pond'}) as names:
            self.enter(app)
        names.assert_called_once_with(SID)
        self.assertNotIn('another agent', app.footer(100))
        app.editor.set('go on then')
        with patch('t3_setup.live_names', return_value={'pond'}):
            self.enter(app)
        self.assertIn('another agent is @pond now', app.footer(100))

    def test_one_that_grew_cold_since_the_question_asks_again(self):
        app = self.opened()
        app.key('text', 'go on')
        self.enter(app)
        app.thread.runs = {'r': dict(id='r', ordinal=1, status='completed', providerThreadId='p',
                                     startedAt=stamp(9000), completedAt=stamp(9000))}
        later(app)
        self.enter(app)
        self.assertEqual(self.done, [])
        self.assertIn('Reloading this chat', app.footer(100))

    def test_one_handed_over_stays_as_it_is(self):
        app = self.opened()
        (self.transfers/SID).write_text('{}')
        app.key('text', 'go on')
        for _ in range(2):
            self.enter(app)
            later(app)
        self.assertEqual((self.done, app.editor.text), ([], 'go on'))
        self.assertIn('not sent: this session has been handed over', app.footer(100))

    def test_the_text_is_back_if_it_fails_once_out_of_the_archive(self):
        app = self.opened(refuse={'message.dispatch': t3_client.T3Error('no room')})
        app.key('text', 'go on')
        self.enter(app)
        later(app)
        self.enter(app)
        self.assertEqual(app.editor.text, 'go on')
        self.assertIn('not sent, but the thread is out of the archive now: no room', app.footer(100))
        # It is a thread like any other now
        self.enter(app)
        self.assertEqual([kind for kind, _ in self.done],
                         ['thread.unarchive', 'message.dispatch', 'message.dispatch'])

    def test_asked_again_after_a_lost_answer_it_is_the_same_command(self):
        app = self.opened(refuse={'thread.unarchive': t3_client.Uncertain('dropped')})
        app.key('text', 'go on')
        self.enter(app)
        later(app)
        app.client.link_up = threading.Event()
        self.enter(app)
        self.assertEqual((len(self.done), app.sending[0]['state']), (1, 'unconfirmed'))
        # Another window has done it meanwhile
        app.client.data[app.thread.id]['thread'] = dict(self.rows[0], archivedAt=None)
        self.refuse['thread.unarchive'] = t3_client.T3Error(
            f'Thread {app.thread.id} is not archived.')
        app.on_t3('link', False)
        app.on_t3('link', True)
        while not app.jobs.empty():
            run, done = app.jobs.get()
            done(run())
        self.assertEqual([kind for kind, _ in self.done],
                         ['thread.unarchive', 'thread.unarchive', 'message.dispatch'])
        self.assertEqual(self.done[0], self.done[1])

    def test_a_window_started_for_an_archived_one(self):
        app = self.app([('Pond', 90)])
        app.leave()
        app.thread, app.want, app.shell = None, 'pond', Shell()
        app.on_t3('shell', dict(kind='snapshot', snapshot=dict(threads=[
            app.client.data[demo_id('codex')]['thread']], projects=[])))
        self.assertTrue(app.picker)
        self.assertIn('no T3 thread "pond"', app.notice)
        self.work(app)
        self.assertEqual((app.thread.id, app.picker), (self.rows[0]['id'], False))
        self.process(app)
        # And back to it from another
        app.open(demo_id('codex'))
        app.key('key', 'c-g')
        self.assertEqual(app.thread.id, self.rows[0]['id'])


class SecondThoughts(Sample):
    """Esc before T3 has shown the turn of a message"""

    def app(self, *a):
        app = super().app(*a)
        self.asked = []
        app.client.command = lambda *a, **kw: self.asked.append((a[0], kw))
        while not app.jobs.empty():
            app.jobs.get()
        return app

    def step(self, app):
        run, done = app.jobs.get()
        try:
            result = run()
        except Exception as error:
            result = error
        done(result)

    def shows(self, app, status, mid):
        t = app.thread
        run = dict(id=mid, ordinal=99, status=status, userMessageId=mid, requestedAt=time.time())
        app.on_t3(app.stream(t), dict(kind='event', sequence=t.sequence + 1,
                                      event=dict(type='run.updated', payload=run)))

    def send(self, app, words='do it', key='enter'):
        app.key('text', words)
        app.key('key', key)
        return app.sending[-1]['mid']

    def stops(self):
        return [kw.get('holdQueue', False) for name, kw in self.asked if name == 'run.interrupt']

    def test_mid_turn_it_is_held(self):
        for steps in (0, 1):
            app = self.app()
            app.thread.runs['run'].update(status='running')
            self.send(app)
            for _ in range(steps):
                self.step(app)
            app.key('key', 'esc')
            while not app.jobs.empty():
                self.step(app)
            self.assertEqual([a[0] for a in self.asked], ['message.dispatch', 'run.interrupt'])
            self.assertEqual(self.stops(), [True], steps)

    def test_one_that_was_refused_holds_nothing(self):
        app = self.app()
        app.thread.runs['run'].update(status='running')

        def refuse():
            raise t3_safety.Refused('no')
        app.guard = lambda *a: refuse
        self.send(app)
        app.key('key', 'esc')
        while not app.jobs.empty():
            self.step(app)
        self.assertEqual((self.stops(), app.editor.text), ([False], 'do it'))

    def test_idle_it_stops_the_turn_that_starts(self):
        app = self.app()
        mid = self.send(app)
        self.step(app)
        app.key('key', 'esc')
        self.assertIn('Stops as soon as it starts', app.footer(80))
        self.assertEqual(self.stops(), [])
        self.shows(app, 'starting', mid)
        self.shows(app, 'running', mid)
        while not app.jobs.empty():
            self.step(app)
        self.assertEqual(len(self.stops()), 1)

    def test_a_second_one_sent_while_it_stops(self):
        app = self.app()
        app.thread.runs['run'].update(status='running')
        app.key('key', 'esc')
        mid = self.send(app)
        app.key('key', 'esc')
        app.thread.runs['run'].update(status='interrupted')
        self.shows(app, 'running', mid)
        self.assertEqual(app.stopping, mid)

    def test_nothing_is_promised_for_what_has_no_turn_of_its_own(self):
        app = self.app()
        app.thread.runs['run'].update(status='running')
        mid = self.send(app)
        self.step(app)
        app.thread.turnItems['given'] = dict(id='given', ordinal=99, type='user_message',
                                             messageId=mid, inputIntent='steer', text='do it')
        app.thread.runs['run'].update(status='completed')
        app.key('key', 'esc')
        self.assertNotIn('Stops as soon', app.footer(80))
        self.assertEqual(self.stops(), [])

    def test_a_message_that_starts_with_an_at(self):
        for paste, words in ((False, '@src/foo.py fix it'), (True, '@src/foo.py fix\n\tthis')):
            for ends in ('esc', 'no list'):
                app = self.app()
                app.key('text', '@')
                app.key('paste' if paste else 'text', words[1:])
                if ends == 'esc':
                    app.key('key', 'esc')
                else:
                    app.mail_jobs.get()[1](OSError('gone'))
                self.assertEqual((app.addressing, app.editor.text), (None, words))
        app = self.app()
        app.key('text', '@')
        app.key('key', 'esc')
        self.assertEqual(app.editor.text, '')

    def test_a_paste_closes_what_covers_the_box(self):
        for cover in (dict(help=True), dict(show_mail=True), dict(review=Mock())):
            app = self.app()
            vars(app).update(cover)
            app.key('paste', 'a\n\tb')
            self.assertEqual((app.editor.text, app.help, app.show_mail, app.review),
                             ('a\n\tb', False, False, None))

    def test_tabs_are_drawn_wide_and_copied_as_tabs(self):
        app = self.app()
        app.key('paste', '\tone\n\t\ttwo')
        rows = self.plain(app)
        self.assertIn('❯     one', [r.rstrip() for r in rows])
        self.assertIn('          two', [r.rstrip() for r in rows])
        self.assertEqual(app.cursor[1], 13)
        app.key('key', 'home')
        app.key('key', 'right')
        self.plain(app)
        self.assertEqual(app.cursor[1], 6)
        self.assertIn(SOURCE % 1, app.editor.shown(0, 4))


class Said(Pointer):
    """A talk of three turns, the second with a message from another agent in it"""
    TEXTS = 'first', 'second', 'third'

    def talk(self, **thread):
        app = self.app()
        app.demo = False
        app.client.data = collections.defaultdict(lambda: dict(thread={}), app.client.data)
        t, app.told = app.thread, []
        t.thread.update(thread)
        t.runs, t.turnItems, t.checkpoints = {}, {}, {'c0': dict(
            id='c0', scopeId='s', status='ready', ordinalWithinScope=0, appRunOrdinal=None)}
        for text in self.TEXTS:
            self.turn(app, text)
        self.item(app, 'run2', 'user_message', '[from ben] by the way', messageId='mail')
        app.client.projection = lambda tid: self.projection(app)
        app.client.command = lambda kind, cid=None, **k: app.told.append((kind, k)) or \
            self.t3_does(app, kind, cid, **k)
        app.free_name = lambda title: title + ' 2'
        return app

    def item(self, app, run, kind, text, **more):
        n = len(app.thread.turnItems)
        app.thread.turnItems[f'i{n}'] = dict(id=f'i{n}', ordinal=n, type=kind, text=text,
                                             runId=run, status='completed', **more)
        app.thread.timeline = None

    def turn(self, app, text, status='completed', ago=9):
        t, n = app.thread, len(app.thread.runs) + 1
        at = (datetime.now(timezone.utc) - timedelta(minutes=ago)).isoformat()
        t.runs[f'run{n}'] = dict(id=f'run{n}', ordinal=n, status=status, userMessageId='m' + text,
                                 requestedAt=at, startedAt=at, completedAt=at,
                                 providerThreadId='p')
        self.item(app, f'run{n}', 'user_message', text, messageId='m' + text)
        self.item(app, f'run{n}', 'assistant_message', f'To {text}')
        t.checkpoints[f'c{n}'] = dict(id=f'c{n}', scopeId='s', status='ready', appRunOrdinal=n,
                                      ordinalWithinScope=n)

    def projection(self, app):
        t = self.was = getattr(self, 'was', None) if app.thread is None else app.thread
        return dict(kind='snapshot', snapshotSequence=1, projection=dict(
            thread=t.thread, runs=list(t.runs.values()), turnItems=list(t.turnItems.values()),
            runtimeRequests=list(t.runtimeRequests.values()),
            providerThreads=list(t.providerThreads.values())))

    def t3_does(self, app, kind, cid, **k):
        if kind == 'checkpoint.rollback':
            last = int(k['checkpointId'][1:])
            for r in app.thread.runs.values():
                if r['ordinal'] > last:
                    app.thread.runs[r['id']] = dict(r, status='rolled_back')

    def esc(self, app, *gaps):
        """Presses so many s apart, and what a moment without a key brings"""
        for gap in gaps:
            self.clock += gap
            app.key('key', 'esc')
        self.clock += .2
        app.mind_back(self.clock)
        return bool(app.rewind)

    def setUp(self):
        self.clock = 1000.0
        for name in ('t3_rewind', 't3_ui', 't3_outside'):
            fake = Mock(wraps=time, monotonic=lambda: self.clock)
            change = patch.object(sys.modules[name], 'time', fake)
            change.start()
            self.addCleanup(change.stop)
        change = patch.object(t3_rewind, 'naming', contextlib.nullcontext)
        change.start()
        self.addCleanup(change.stop)

    def asked(self, app):
        """The jobs of this, not those of the look of the window"""
        jobs = []
        while not app.jobs.empty():
            jobs.append(app.jobs.get())
        return [job for job in jobs if job and job[0].__qualname__.startswith('Rewind.')]

    def job(self, app):
        """What T3 is asked, and what the window makes of the answer"""
        (run, done), = self.asked(app)
        try:
            result = run()
        except Exception as error:
            result = error
        done(result)


class Rewinding(Said):
    def test_two_esc_and_only_two(self):
        for gaps, opens in (((9, .2), True), ((9, .7), True), ((9,), False), ((9, 1), False),
                            ((9, .1, .1), False), ((9, .1, .1, .1), False),
                            ((9, .5, .03, .03, .03, .03), False),  # held down
                            ((9, .5, .03, .03, 1, .2), True), ((9, .01), False)):
            app = self.talk()
            self.assertEqual(self.esc(app, *gaps), opens, gaps)
        app.close_back()
        app.key('text', 'x')
        self.assertFalse(self.esc(app, 9, .2), 'over a draft')
        app.key('key', 'c-c')
        self.assertFalse(self.esc(app, 9) or app.key('text', 'x') or app.key('key', 'backspace') or
                         self.esc(app, .2), 'something was typed in between')

    def test_not_from_stopping_a_turn(self):
        app = self.talk()
        self.turn(app, 'fourth', 'running')
        self.assertFalse(self.esc(app, 9, .2))
        self.assertEqual(app.stopping, 'run4')
        # It is over, and he still presses
        app.stopping = None
        ago = timedelta(seconds=20)
        app.thread.runs['run4'].update(
            status='interrupted', completedAt=(datetime.now(timezone.utc) - ago).isoformat())
        self.assertFalse(self.esc(app, .1, .2) or self.esc(app, .1, .2))
        self.assertTrue(self.esc(app, 2, .2))
        app.close_back()
        # What is left of a turn may still come
        app.thread.runs['run4'].update(completedAt=datetime.now(timezone.utc).isoformat())
        self.assertFalse(self.esc(app, 9, .2))

    def test_with_vim_keys_after_the_one_that_leaves_insert(self):
        for mode, gaps, opens in (
                ('INSERT', (9, .2), False), ('INSERT', (9, .2, .2), True),
                ('INSERT', (9, 5, .2), True), ('INSERT', (9, .2, .2, .1), False),
                ('INSERT', (9, .5, .03, .03, .03), False),  # held down
                ('NORMAL', (9, .2), True), ('NORMAL', (9,), False), ('VISUAL', (9, .2), False)):
            app = self.talk()
            app.editor = t3_vim.Vim()
            app.editor.mode = mode
            self.assertEqual(self.esc(app, *gaps), opens, (mode, gaps))
        # The first was meant to stop a turn, which ended by itself
        app = self.talk()
        app.editor = t3_vim.Vim()
        self.turn(app, 'fourth', 'running')
        self.assertFalse(self.esc(app, 9))
        app.thread.runs['run4']['status'] = 'completed'
        self.assertFalse(self.esc(app, .1, .2))
        # What he types there is vim's as always
        app.open_back()
        app.key('text', 'i')
        app.key('text', 'x')
        self.assertEqual((app.rewind, app.editor.mode, app.editor.text), (None, 'INSERT', 'x'))

    def test_by_its_command(self):
        app = self.talk()
        app.editor.set('/rewind')
        app.submit()
        self.assertEqual((app.editor.text, len(app.rewind['rows'])), ('', 3))

    def test_the_question_says_what_goes_and_a_second_enter_does_it(self):
        app = self.talk()
        app.open_back()
        rows = self.paint(app)
        at = next(i for i, row in enumerate(rows) if row.startswith(' Go back'))
        self.assertEqual([row.split()[0] for row in rows[at + 1:at + 5]], ['first', 'second', 'third', '❯'])
        for key in ('up', 'up', 'enter'):
            app.key('key', key)
        text = ' '.join(' '.join(self.paint(app)).split())
        self.assertIn("Enter again goes back for good: 2 of your messages, 2 of the agent's and "
                      '1 from other agents go. Files stay as they are. Tab forks there instead, '
                      'and nothing goes', text)
        app.key('key', 'enter')  # held down
        self.clock += .2
        app.key('key', 'enter')
        self.assertEqual(self.asked(app), [])
        self.clock += 1
        app.key('key', 'enter')
        self.assertIn('second', json.loads(app.drafts.path.read_text())['cleared'][0][1])
        self.job(app)
        self.assertEqual(app.told, [('checkpoint.rollback', dict(
            threadId=app.thread.id, scopeId='s', checkpointId='c1', restoreFiles=False))])
        self.assertEqual(app.editor.text, 'second')
        self.assertNotIn('third', ' '.join(self.paint(app)))
        app.key('key', 'down')
        self.assertEqual(app.editor.text, 'third')
        app.key('key', 'down')
        self.assertEqual(app.editor.text, '')

    def test_the_question_offers_a_fork_only_where_there_is_one(self):
        for ups, status, words in ((2, 'completed', 'Tab forks there'),
                                   (3, 'completed', '/new starts afresh'),
                                   (2, 'interrupted', '/new starts afresh')):
            app = self.talk()
            app.thread.runs['run1']['status'] = status
            app.open_back()
            for _ in range(ups):
                app.key('key', 'up')
            app.key('key', 'enter')
            self.assertIn(f'as they are. {words} instead, and nothing goes',
                          ' '.join(' '.join(self.paint(app)).split()))
            app.key('key', 'tab')
            self.assertEqual(bool(self.asked(app)), words[0] == 'T', app.notice)
            # The same where T3 cannot go back
            app = self.talk()
            app.thread.runs['run1']['status'] = status
            app.thread.checkpoints.clear()
            app.open_back()
            app.rewind['at'] = len(app.rewind['rows']) - ups
            app.key('key', 'enter')
            self.assertIn('cannot go back', app.notice)
            self.assertEqual('tab forks' in app.notice, words[0] == 'T')

    def test_never_with_the_files(self):
        for path in (REPO/'fleet').glob('t3_*.py'):
            for given in re.findall(r'restoreFiles\W+(\w+)', path.read_text()):
                self.assertEqual(given, 'False', path.name)

    def test_a_draft_and_the_stash_stay(self):
        app = self.talk()
        app.stash = 'put aside'
        app.open_back()
        app.key('key', 'up')
        app.key('key', 'enter')
        self.clock += 1
        app.key('key', 'enter')
        for letter in 'new':
            app.key('text', letter)
        app.key('key', 'enter')
        self.assertIn('then enter sends this', app.notice)
        self.assertEqual((app.editor.text, app.sending), ('new', []))
        self.job(app)
        self.assertEqual((app.editor.text, app.stash), ('new', 'put aside'))
        self.assertIn('up has what went', app.notice)
        app.key('key', 'up')
        self.assertEqual(app.editor.text, 'third')
        app.key('key', 'esc')
        self.assertEqual(app.editor.text, 'new')

    def test_what_is_no_key_of_the_list_goes_where_it_always_goes(self):
        app = self.talk()
        for kind, value, text in (('text', 'f', 'f'), ('text', '1', 'f1'), ('paste', 'ab', 'f1ab'),
                                  ('key', 'backspace', 'f1a')):
            app.open_back()
            app.key(kind, value)
            self.assertEqual((app.rewind, app.editor.text), (None, text))
        app.open_back()
        app.key('key', 'c-p')
        self.assertTrue(app.picker and not app.rewind)

    def test_refused_with_the_reason(self):
        def run(status, **more):
            return lambda app: (self.turn(app, 'fourth', status), app.thread.runs['run4'].update(more))

        def put(name, value):
            return lambda app: setattr(app, name, value)
        for change, word in (
                (run('running'), 'turn is running'), (run('queued'), 'wait in the queue'),
                (run('queued', queueHeld=True), 'wait in the queue'),
                (put('stopping', 'run3'), 'turn is running'), (put('given', {'x'}), 'turn is running'),
                (put('sending', [dict(state='unconfirmed', cid='x', mid='x', text='x')]), 'not confirmed'),
                (put('link', 'closed'), 'No connection'), (put('untaken', ['x']), 'finding out'),
                (lambda app: app.thread.turnItems['i0'].update(status='pending'), 'has not read'),
                (lambda app: app.thread.runtimeRequests.update(r=dict(
                    id='r', status='pending', kind='command', createdAt='x')), 'asks something'),
                (lambda app: app.thread.thread.update(archivedAt='x'), 'in the archive'),
                (lambda app: app.thread.thread.update(lineage=dict(
                    relationshipToParent='subagent')), 'subagent'),
                (lambda app: app.thread.providerThreads['p'].update(
                    pendingBackgroundTasks=[dict(id='x')]), 'in the background')):
            for way in ('/rewind', '/branch'):
                app = self.talk()
                change(app)
                app.slash(way)
                self.assertIn(word, app.notice)
                self.assertEqual((app.rewind, app.going, self.asked(app)), (None, '', []))
            # The same while the list is open
            app = self.talk()
            app.open_back()
            change(app)
            app.mind_back(0)
            self.assertIn(word, app.notice)
            self.assertIsNone(app.rewind)

    def test_what_comes_between_the_question_and_t3(self):
        def news(app):
            self.turn(app, 'from elsewhere')

        def held(app):
            app.guard_says = t3_safety.Refused('held', 'open in a terminal (pid 7)')
        for change, word in ((news, 'Something new'), (held, 'open in a terminal')):
            for key in ('enter', 'tab'):
                app = self.talk()
                app.guard_says = None

                def guard():
                    if app.guard_says:
                        raise app.guard_says
                app.guard = lambda *a: guard
                was = app.cleared
                app.open_back()
                app.key('key', 'up')
                app.key('key', key)
                self.clock += 1
                if key == 'enter':
                    app.key('key', key)
                change(app)
                self.job(app)
                self.assertIn(word, app.notice)
                self.assertEqual((app.told, app.editor.text, app.cleared, app.going), ([], '', was, ''))

    def test_t3_says_yes_and_then_fails(self):
        app = self.talk()
        app.client.command = lambda kind, cid, **k: app.thread.thread.update(
            rollbackFailure=dict(requestId=cid, message='The provider could not'))
        app.open_back()
        app.key('key', 'up')
        app.key('key', 'enter')
        self.clock += 1
        app.key('key', 'enter')
        self.job(app)
        self.assertIn('Did not go back: The provider could not', app.notice)
        self.assertEqual((app.editor.text, app.cleared), ('', []))

    def test_a_lost_answer_is_asked_for_with_the_same_id(self):
        app, ids = self.talk(), []

        def command(kind, cid, **k):
            ids.append(cid)
            if len(ids) < 3:
                raise t3_client.Uncertain('dropped')
            self.t3_does(app, kind, cid, **k)
        app.client.command = command
        app.open_back()
        app.key('key', 'up')
        app.key('key', 'enter')
        self.clock += 1
        app.key('key', 'enter')
        self.job(app)
        self.assertEqual((len(ids), len(set(ids)), app.editor.text), (3, 1, 'third'))

    def go(self, app, ups=1):
        app.open_back()
        for _ in range(ups):
            app.key('key', 'up')
        app.key('key', 'enter')
        self.clock += 1
        app.key('key', 'enter')

    def test_a_message_while_the_link_is_lost(self):
        app, n = self.talk(), []
        does = app.client.command

        def command(kind, cid, **k):
            n.append(1)
            if len(n) == 1:
                raise t3_client.Unsent('link lost')
            if len(n) == 2:
                self.turn(app, 'from elsewhere')
                raise t3_client.Unsent('link lost')
            does(kind, cid, **k)
        app.client.command = command
        self.go(app)
        self.job(app)
        self.assertEqual((app.told, app.thread.runs['run4']['status']), ([], 'completed'))

    def test_a_lost_answer_after_t3_did_it_and_something_new_came(self):
        app = self.talk()

        def command(kind, cid, **k):
            app.told.append(kind)
            self.t3_does(app, kind, cid, **k)
            app.thread.thread['rollbackRequestId'] = cid
            self.turn(app, 'from elsewhere', 'running')
            raise t3_client.Uncertain('dropped')
        app.client.command = command
        self.go(app)
        self.job(app)
        self.assertEqual((app.told, app.editor.text), (['checkpoint.rollback'], 'third'))

    def test_enter_held_through(self):
        app = self.talk()
        self.go(app)
        for _ in range(12):
            self.clock += .03
            app.key('key', 'enter')
        self.job(app)
        self.clock += .03
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], [])

    def test_enter_as_it_arrives(self):
        app = self.talk()
        self.go(app)
        for c in 'new':
            self.clock += .1
            app.key('text', c)
        self.clock += .5
        app.key('key', 'enter')
        self.clock += .5
        self.job(app)
        app.key('key', 'enter')
        self.assertNotIn('third', [m['text'] for m in app.sending])

    def test_tab_held_into_the_fork(self):
        app = self.talk(title='gears')
        app.open_back()
        app.key('key', 'up')
        app.key('key', 'tab')
        for _ in range(12):
            self.clock += .03
            app.key('key', 'tab')
        self.job(app)
        app.thread.loaded = True
        self.clock += .03
        app.key('key', 'tab')
        self.assertEqual([m['text'] for m in app.sending], [])

    def test_enter_as_the_fork_arrives(self):
        app = self.talk(title='gears')
        app.open_back()
        app.key('key', 'up')
        app.key('key', 'tab')
        for c in 'typed':
            self.clock += .1
            app.key('text', c)
        self.job(app)
        app.thread.loaded = True
        self.clock += .05
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], [])

    def test_a_fork_with_nothing_brought_in_sends_at_once(self):
        app = self.talk(title='gears')
        app.slash('/branch')
        app.key('text', 'on')
        self.job(app)
        app.thread.loaded = True
        self.clock += .05
        app.key('key', 'enter')
        self.assertEqual(app.editor.text, '')

    def test_fork_while_a_mail_is_written(self):
        app = self.talk(title='gears')
        app.slash('/branch')
        app.recipient = dict(on='t3', name='ben', target='x', mid='0' * 36, host=None)
        app.key('text', 'mail text')
        self.job(app)
        self.assertIn('mail text', json.dumps(app.record()))

    def test_older_cleared_stay(self):
        app = self.talk()
        app.cleared = [[0, f'old {n}'] for n in range(20)]
        self.go(app, 2)
        self.job(app)
        self.assertIn('old 0', json.dumps(app.record()))

    def test_more_than_twenty(self):
        app = self.talk()
        for n in range(25):
            self.turn(app, f'more {n}')
        self.go(app, 27)
        self.job(app)
        self.assertIn('more 24', json.dumps(app.record()))

    def test_branch_after_a_stop(self):
        for ups, run, words in ((1, 'run3', 'without the last 2 turns, not'),
                                (2, 'run3', 'without the last turn, not'), (3, 'run3', 'folder'),
                                (0, 'run6', 'folder')):
            app = self.talk()
            for text, status in (('fourth', 'interrupted'), ('fifth', 'failed'),
                                 ('sixth', 'completed')):
                self.turn(app, text, status)
            app.open_back()
            for _ in range(ups):
                app.key('key', 'up')
            app.key('key', 'tab')
            self.job(app)
            self.assertEqual(app.told[0][1]['sourcePoint'], {'type': 'run', 'runId': run}, ups)
            self.assertIn(words, app.notice)
            self.assertEqual(words == 'folder', app.notice.endswith('folder'), ups)
        app = self.talk()
        for r in app.thread.runs.values():
            r['status'] = 'interrupted'
        app.slash('/branch')
        self.assertEqual((self.asked(app), app.going), ([], ''))
        self.assertIn('No turn has finished', app.notice)

    def test_refused_keeps_what_was_cleared_meanwhile(self):
        app = self.talk()
        self.go(app)
        app.key('text', 'dear')
        app.key('key', 'c-c')
        self.turn(app, 'from elsewhere')
        self.job(app)
        self.assertIn('dear', json.dumps(app.record()))

    def test_refused_is_told_elsewhere(self):
        app = self.talk()
        self.go(app)
        self.turn(app, 'from elsewhere')
        (run, done), = self.asked(app)
        try:
            result = run()
        except Exception as e:
            result = e
        app.open('other')
        done(result)
        self.assertIn('Did not go back', app.notice)

    def test_list_does_not_follow_into_another_thread(self):
        app = self.talk()
        app.open_back()
        app.open('other')
        app.mind_back(self.clock)
        self.assertIsNone(app.rewind)

    def test_image_and_stash_with_fork(self):
        app = self.talk(title='gears')
        app.stash = 'aside'
        d = app.drafts.path
        app.slash('/branch')
        self.job(app)
        self.assertIn('aside', d.read_text())

    def test_which_point_is_before_a_message(self):
        def marks(app):
            return [(p['text'], (p['mark'] or {}).get('id')) for p in t3_rewind.points(app.thread)]
        app = self.talk()
        self.assertEqual(marks(app), [('first', 'c0'), ('second', 'c1'), ('third', 'c2')])
        # One taken out of the queue leaves a point of a handoff, which T3 refuses
        self.turn(app, 'never', 'cancelled')
        app.thread.checkpoints['c4'].update(appRunOrdinal=None, conversationOnly=True)
        self.turn(app, 'fifth')
        self.assertEqual(marks(app)[-1], ('fifth', 'c3'))
        # Another repository in the folder has points of its own
        app.thread.checkpoints['r2'] = dict(app.thread.checkpoints['c2'], id='r2', scopeId='other')
        app.thread.repositories = {'other'}
        self.assertEqual(marks(app)[2], ('third', 'c2'))
        # T3 leaves out old turns: the first one here is not the start
        del app.thread.runs['run1']
        self.assertEqual(marks(app)[0], ('second', None))
        app.open_back()
        app.rewind['at'] = 0
        app.key('key', 'enter')
        self.assertFalse(app.rewind['asked'])
        self.assertIn('cannot go back', app.notice)

    def test_a_fork_of_its_own_name_with_the_text_in_its_box(self):
        app = self.talk(title='gears')
        source = app.thread.id
        app.open_back()
        app.key('key', 'up')
        app.key('key', 'tab')
        app.key('text', 'typed on')
        self.job(app)
        (kind, k), = app.told
        self.assertEqual((kind, k['sourceThreadId'], k['title'], k['sourcePoint']), (
            'thread.fork', source, 'gears 2', {'type': 'run', 'runId': 'run2'}))
        self.assertEqual((app.thread.id, app.editor.text), (k['targetThreadId'], 'third\n\ntyped on'))
        self.assertIn('@gears-2 is the fork · it works in the same folder', app.notice)
        app = self.talk(title='gears 2', forkedFrom=dict(type='run'))
        app.slash('/branch')
        self.job(app)
        self.assertEqual([app.told[0][1][n] for n in ('title', 'sourcePoint')],
                         ['gears 2', {'type': 'run', 'runId': 'run3'}])
        self.assertEqual(app.editor.text, '')

    def test_nothing_to_fork_before_the_first(self):
        app = self.talk()
        app.open_back()
        app.rewind['at'] = 0
        app.key('key', 'tab')
        self.assertIn('/new starts afresh', app.notice)
        self.assertEqual(self.asked(app), [])

    def test_a_fork_is_as_cold_as_its_source(self):
        def item(ago, **more):
            at = (datetime.now(timezone.utc) - timedelta(minutes=ago)).isoformat()
            return dict(item=dict(dict(id=str(ago), runId='r', type='assistant_message',
                        nativeItemRef=dict(driver='claudeAgent'), completedAt=at), **more),
                        sourceThreadId='source')

        def refused(*items, runs=()):
            t = Thread('fork')
            t.apply(dict(kind='snapshot', snapshotSequence=1, projection=dict(
                thread=dict(title='x'), visibleTurnItems=list(items), runs=list(runs))))
            try:
                t3_safety.guard(t)()
            except t3_safety.Refused as error:
                t3_safety.guard(t, True)()
                return error.kind
        note = item(0, type='fork', runId=None, nativeItemRef=None)
        self.assertEqual(refused(item(70), note), 'cold')
        self.assertIsNone(refused(item(50), note))
        self.assertIsNone(refused(item(70, nativeItemRef=dict(driver='codex')), note))
        self.assertIsNone(refused(item(70), note, runs=[dict(
            id='own', ordinal=1, status='running', providerThreadId='p')]))

    def test_going_back_makes_no_cold_thread_warm(self):
        app = self.talk()
        for r in app.thread.runs.values():
            r.update(completedAt=(datetime.now(timezone.utc) - timedelta(hours=3)).isoformat())
        was = app.thread.ran()
        app.thread.runs['run3'].update(status='rolled_back', completedAt=stamp(0))
        self.assertAlmostEqual(app.thread.ran(), was, 2)
        self.assertAlmostEqual(app.thread.had(app.thread.provider().get('providerInstanceId'))[1], was, 2)

    # how the parts of the window meet

    def new_thread(self, *words):
        app = self.app()
        app.cache_folder().mkdir(parents=True, exist_ok=True)
        app.starting = dict(state='failed', error='no', launch=dict(title='x', selection=dict(
            instanceId='claudeAgent')))
        for word in words:
            app.key('text', word)
        return app

    def test_what_was_typed_for_a_thread_that_did_not_start(self):
        app = self.new_thread('for the new one')
        app.key('key', 'esc')
        self.assertIsNone(app.starting)
        app.open(demo_id('codex'))
        self.assertIn('for the new one', app.unsent)
        self.assertIn('/new', app.notice or '/new')
        app.open_panel('new')
        self.assertIn('for the new one', app.typed())

    def test_what_he_cleared_there_too(self):
        app = self.new_thread('for the new one')
        app.key('key', 'c-c')
        app.key('key', 'esc')
        self.assertIn('for the new one', app.unsent)

    def test_a_draft_there_under_an_earlier_message(self):
        for key in ('esc', 'tab'):
            for more in ('', '!'):
                app = self.new_thread('cleared')
                for kind, value in (('key', 'c-c'), ('text', 'my draft'), ('key', 'up'),
                                    ('text', more), ('key', key)):
                    if value:
                        app.key(kind, value)
                self.assertIn('my draft', app.unsent if more or key == 'tab' else app.editor.text)
                self.assertEqual('cleared!' in app.unsent, bool(more) and key == 'esc')

    def test_ctrl_c_in_the_picker(self):
        app = self.talk()
        app.key('key', 'c-p')
        app.key('text', 'g')
        app.key('key', 'c-c')
        self.assertEqual((app.picker, app.running), (False, True))
        # No thread under it: as elsewhere, first the words, then twice
        app.leave()
        app.picker = True
        app.key('text', 'g')
        for text, running in ('', True), ('', True), ('', False):
            app.key('key', 'c-c')
            self.assertEqual((app.filter.text, app.running), (text, running))

    def test_the_draft_under_an_earlier_message_that_was_changed(self):
        app = self.talk()
        app.editor.set('my draft')
        for kind, value in (('key', 'up'), ('text', '!'), ('key', 'c-c'), ('key', 'up')):
            app.key(kind, value)
        self.assertEqual(app.editor.text, 'third!')
        app.key('key', 'up')
        self.assertEqual(app.editor.text, 'my draft')

    def test_an_answer_cleared_with_ctrl_c(self):
        app = self.words_for_a_question()
        app.key('key', 'c-c')
        app.key('key', 'tab')
        app.key('key', 'up')
        self.assertEqual(app.editor.text, 'own words')

    def test_an_image_that_t3_has_no_more(self):
        """The mark of an earlier message's image is words again before going back is over"""
        for refused in (False, True):
            app = self.talk()
            app.cache_folder().mkdir(parents=True, exist_ok=True)
            app.thread.turnItems['i4'].update(
                text='[Image 1] third', attachments=[dict(id='x', type='image', name='x.png')])
            app.client.attachment = Mock(side_effect=t3_client.T3Error('gone'))
            self.go(app)
            for ready in list(app.image_reads.values()):
                ready.wait(5)
            self.process_done(app)
            if refused:
                self.turn(app, 'from elsewhere')
            self.job(app)
            self.assertEqual(app.editor.text, '' if refused else '[Image 1] third')
            self.assertEqual(app.cleared, [] if refused else [[2, '[Image 1] third']])

    def process_done(self, app):
        while not app.events.empty():
            kind, done, result = app.events.get()
            if kind == 'done':
                done(result)

    def test_it_is_on_disk_at_once(self):
        app = self.new_thread('for the new one')
        app.key('key', 'esc')
        kept = ''.join(p.read_text() for p in app.cache_folder().glob('*.json'))
        self.assertIn('for the new one', kept)

    def ready(self, app):
        app.client.link_up = threading.Event()
        app.client.link_up.set()
        self.assertTrue(app.safe())

    def test_no_new_version_while_t3_goes_back_or_forks(self):
        app = self.talk()
        self.ready(app)
        self.go(app)
        self.assertFalse(app.safe())
        self.assertIn('Going back', ' '.join(self.plain(app)))
        self.job(app)
        app.editor.set('')
        app.recall = None
        self.assertTrue(app.safe())
        app.slash('/branch')
        app.notice = ''
        self.assertFalse(app.safe())
        self.assertIn('Forking', ' '.join(self.plain(app)))

    def test_no_new_version_under_the_open_list(self):
        app = self.talk()
        app.touched, app.new_spread = 0, 0
        self.assertTrue(app.unused(self.clock))
        app.open_back()
        self.assertFalse(app.unused(self.clock))

    def test_no_new_version_before_the_turn_has_what_was_meant_for_it(self):
        app = self.talk()
        self.ready(app)
        self.turn(app, 'fourth', 'running')
        self.turn(app, 'now', 'queued')
        app.eager = {'mnow': None}
        self.assertFalse(app.safe())
        app.thread.runs['run5']['status'] = 'cancelled'
        self.assertTrue(app.safe())

    def test_another_thread_can_be_written_to_meanwhile(self):
        app = self.talk()
        self.go(app)
        app.open('other')
        app.thread.loaded = True
        app.editor.set('hello')
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['hello'])
        self.assertNotIn('Going back', app.footer(150))

    def test_the_footer_of_mail_and_of_an_ended_thread(self):
        app = self.talk()
        app.recipient = dict(on='t3', name='ben', target='x', mid='0' * 36, host=None)
        self.assertNotIn('ctrl-p', app.footer(150))
        self.assertIn('esc', app.footer(150))
        app.recipient, app.thread.ended = None, 'This thread was deleted'
        self.assertNotIn('enter sends', app.footer(150))

    def words_for_a_question(self):
        app = self.talk()
        self.turn(app, 'fourth', 'running')
        app.thread.runtimeRequests = {'r': dict(id='r', kind='user_input', status='pending',
                                                createdAt='2026-12-24T00:00:00Z')}
        app.thread.turnItems['q'] = dict(
            id='q', type='user_input_request', requestId='r', ordinal=999, runId='run4',
            questions=[dict(id='q', question='Which?', multiSelect=False, options=[
                dict(label=x, description=x) for x in ('Red', 'Blue')])])
        app.enter_focus()
        for key in ('down', 'down'):
            app.key('key', key)
        for letter in 'own words':
            app.key('text', letter)
        return app

    def test_words_for_a_question_that_is_gone(self):
        for how in ('open', 'end'):
            app = self.words_for_a_question()
            app.thread.runtimeRequests['r']['status'] = 'resolved'
            app.focus['gone'] = True
            path = app.drafts.path
            app.open('other') if how == 'open' else (app.closed_words(True), app.save())
            self.assertIn('own words', path.read_text(), how)

    def test_words_for_a_question_he_left_with_tab(self):
        for sent in (False, True):
            app = self.words_for_a_question()
            app.key('key', 'enter' if sent else 'tab')
            app.thread.runtimeRequests['r']['status'] = 'resolved'
            app.closed_words()
            self.assertEqual([text for _, text in app.cleared], [] if sent else ['own words'])
            app.closed_words()
            self.assertEqual(len(app.cleared), not sent)
        # Still open: they wait there, also after another thread
        app = self.words_for_a_question()
        tid = app.thread.id
        app.key('key', 'tab')
        app.open('other')
        app.thread.loaded = True
        app.closed_words()
        self.assertEqual((app.cleared, app.half), ([], {('r', 0): 'own words'}))
        self.assertEqual(app.asked_in, {'r': tid})

    def test_words_for_a_question_closed_while_he_was_elsewhere(self):
        app = self.words_for_a_question()
        t, tid, path = app.thread, app.thread.id, app.drafts.path
        app.open('other')
        self.assertIn('own words', path.read_text())
        t.runtimeRequests['r']['status'] = 'resolved'
        was, app.thread = app.thread, t
        snapshot = self.projection(app)
        app.thread = was
        app.open(tid)
        app.on_t3(app.stream(app.thread), dict(snapshot))
        self.assertTrue(app.thread.loaded)
        app.save()
        self.assertIn('own words', path.read_text())


class Suggesting(Said):
    """What T3 offers for the next message"""
    def offered(self, run='run3', text='run the  tests\x1b[2J\n', **thread):
        app = self.talk(**thread)
        app.guess = dict(runId=run, text=text)
        return app

    def box(self, app):
        rows = self.paint(app)
        return next(row for row in rows if row.startswith('❯') and rows[rows.index(row) - 1][:1] == '─')

    def test_grey_until_something_is_written(self):
        app = self.offered()
        self.assertEqual(self.box(app).strip(), '❯ run the tests')
        self.assertIn('tab takes the suggestion', self.paint(app)[-1])
        app.key('text', 'x')
        self.assertEqual(self.box(app).strip(), '❯ x')
        app.key('key', 'backspace')
        self.assertEqual(self.box(app).strip(), '❯ run the tests')

    def test_enter_never_sends_it(self):
        app = self.offered()
        for key in ('enter', 'c-enter', 'enter'):
            app.key('key', key)
        self.assertEqual((app.sending, app.editor.text), ([], ''))

    def test_tab_or_right_takes_it_and_enter_then_sends(self):
        for key in ('tab', 'right'):
            for made in (t3_input.Editor, t3_vim.Vim):
                for mode in ('INSERT', 'NORMAL')[:1 + (made is t3_vim.Vim)]:
                    app = self.offered()
                    app.editor = made()
                    if made is t3_vim.Vim:
                        app.editor.mode = mode
                    for _ in range(4):  # held down
                        app.key('key', key)
                        self.clock += .03
                    self.assertEqual((app.editor.text, app.sending), ('run the tests', []), (key, mode))
                    app.key('key', 'enter')
                    self.assertEqual([m['text'] for m in app.sending], ['run the tests'])
                    self.assertEqual(app.suggested(), '')

    def test_taken_it_is_a_draft(self):
        app = self.offered()
        app.key('key', 'tab')
        app.key('text', ' again')
        self.assertEqual(app.record()['draft'], 'run the tests again')
        app.key('key', 'c-_')
        app.key('key', 'c-_')
        self.assertEqual((app.editor.text, app.suggested()), ('', 'run the tests'))

    def test_only_for_what_was_said_last(self):
        def put(name, value):
            return lambda app: setattr(app, name, value)
        for n, change in enumerate((
                       lambda app: self.turn(app, 'fourth', 'running'),
                       lambda app: self.turn(app, 'fourth', 'queued'),
                       lambda app: self.turn(app, 'fourth'),
                       lambda app: app.thread.runs['run3'].update(status='rolled_back'),
                       lambda app: app.thread.runs['run3'].update(status='interrupted'),
                       lambda app: app.thread.thread.update(archivedAt='x'),
                       lambda app: app.shell.threads[app.thread.id].update(
                           lineage=dict(relationshipToParent='subagent')),
                       lambda app: app.thread.runs.clear(),
                       put('given', {'x'}), put('going', 'Going back…'), put('guess', None),
                       put('guess', dict(kind='ended', error='unknown')),
                       put('sending', [dict(state='sending', cid='x', mid='x', text='x')]))):
            app = self.offered()
            change(app)
            app.thread.timeline = None
            self.assertEqual(app.suggested(), '', n)
            app.key('key', 'tab')
            self.assertEqual(app.editor.text, '')
        # One taken back out of the queue
        app = self.offered()
        self.turn(app, 'fourth', 'cancelled')
        self.assertEqual(app.suggested(), 'run the tests')

    def test_a_question_that_outlived_its_turn_comes_first(self):
        app = self.app(demo_id('permission'))
        for run in app.thread.runs.values():
            run['status'] = 'completed'
        last = max(app.thread.runs.values(), key=lambda r: r['ordinal'])
        app.guess = dict(runId=last['id'], text='run the tests')
        self.assertEqual(app.suggested(), '')
        app.key('key', 'tab')
        self.assertTrue(app.focus)
        self.assertEqual(app.editor.text, '')
        app.thread.runtimeRequests.clear()
        self.assertEqual(app.suggested(), 'run the tests')

    def test_of_the_thread_that_is_open(self):
        app = self.app()
        app.on_t3('guess ' + app.thread.id, dict(runId='x', text='mine'))
        self.assertEqual(app.guess['text'], 'mine')
        app.on_t3('guess another', dict(runId='x', text='of another'))
        self.assertEqual(app.guess['text'], 'mine')
        asked = []
        app.client.subscribe = lambda *a: asked.append(a)
        app.client.unsubscribe = lambda name: asked.append(name)
        was = app.thread.id
        app.open(demo_id('permission'))
        self.assertIsNone(app.guess)
        self.assertIn('guess ' + was, asked)
        self.assertIn(('guess ' + app.thread.id, 'orchestration.subscribePromptSuggestion',
                       {'threadId': app.thread.id}), asked)

    def test_a_long_one_is_cut_only_on_the_screen(self):
        app = self.offered(text='word ' * 60)
        self.assertLessEqual(max(map(width, self.paint(app, w=60))), 60)
        app.key('key', 'tab')
        self.assertEqual(len(app.editor.text.split()), 60)


class InOwnEditor(Said):
    """ctrl-x ctrl-e, with scripts for an editor: $1 is the file"""
    def app(self, *a, **k):
        app = super().app(*a, **k)
        app.client.link_up = threading.Event()
        app.client.link_up.set()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        master, self.tty = os.openpty()
        for fd in (master, self.tty):
            self.addCleanup(os.close, fd)
        os.set_blocking(master, False)
        over = threading.Event()

        def read():  # on macOS a change of the terminal waits until all written is read
            while not over.wait(.01):
                with contextlib.suppress(OSError):
                    os.read(master, 65536)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        self.addCleanup(reader.join)
        self.addCleanup(over.set)
        for change in (patch.object(t3_outside.sys, 'stdout', Mock(fileno=lambda: self.tty)),
                       patch.object(t3_outside, 'PATIENCE', .2)):
            change.start()
            self.addCleanup(change.stop)
        app.terminal = t3_outside.termios.tcgetattr(self.tty)
        app.paint = lambda: None
        self.opens_with(app, 'true')
        return app

    def opens_with(self, app, script):
        path = self.folder/'edits'
        path.write_text(script)
        app.edits_with = ['sh', str(path)], dict(os.environ)

    def ask(self, app):
        app.key('key', 'c-x')
        app.key('key', 'c-e')
        app.mind_outside(self.tty)

    def edited(self, app, script):
        self.opens_with(app, script)
        self.ask(app)
        app.outside['child'].wait(10)
        app.mind_outside(self.tty)
        self.assertIsNone(app.outside)

    def test_what_comes_back(self):
        one, two = chr(t3_images.FIRST), chr(t3_images.FIRST + 1)
        for had, script, text in (
                ('a\nb', 'true', 'a\nb'), ('a\n', 'true', 'a\n'), ('', 'true', ''),
                ('a', 'printf "b" > $1', 'b'), ('a', 'printf "b\\r\\nc\\n\\n" > $1', 'b\nc\n'),
                ('', 'printf "new\\033[2J\\001\\n" > $1', 'new[2J'),
                (f'{one} and {two}', 'true', f'{one} and {two}'),
                (f'{one} and {two}', 'printf "[Image 2] [Image 3] [Image 0]" > $1',
                 f'{two} [Image 3] [Image 0]'),
                ('no [Image 1]', 'true', 'no [Image 1]'),
                ('a', 'printf "\\364\\210\\200\\200 \\377" > $1', '\ufffd \ufffd'),
                ('a', 'exit 3', 'a'), ('a', 'rm $1', 'a'),
                ('a', 'printf "half" > $1; kill -9 $$', 'a')):
            with self.subTest(had=had, script=script):
                app = self.app()
                app.key('paste', had) if had else None
                app.editor.set(had)
                self.edited(app, script)
                self.assertEqual((app.editor.text, app.editor.at), (text, len(text)))
                self.assertFalse(app.sending)
                if text != had:
                    app.editor.undo()
                    self.assertEqual(app.editor.text, had)
                else:
                    self.assertFalse(app.editor.steps, 'nothing to undo')
        self.assertEqual(app.editor.killed, 'half')
        self.assertIn('ended with -9 · ctrl-y has', app.notice)
        self.assertEqual(app.cleared[-1][1], 'half')
        self.assertEqual(list((app.cache_folder()/'edits').iterdir()), [])

    def test_an_emptied_box_can_be_had_again(self):
        app = self.app()
        app.key('text', 'all of it')
        self.edited(app, ': > $1')
        self.assertEqual((app.editor.text, app.cleared[-1][1]), ('', 'all of it'))
        app.key('key', 'c-y')
        self.assertEqual(app.editor.text, 'all of it')

    KILLED = 'printf saved > $1; trap \'%s; exit 1\' TERM; : > ready; sleep 30 & wait'

    def ended(self, app, script):
        """The window ends while a script edits"""
        ready = self.folder/'ready'
        ready.unlink(missing_ok=True)
        self.opens_with(app, script.replace(': > ready', f': > {ready}'))
        self.ask(app)
        self.assertTrue(t3_client.wait_until(ready.exists, 10))
        app.end_outside()

    def test_what_was_not_saved_is_kept_when_the_window_ends(self):
        nano, vim = 'printf rescued > $1.save', 'printf x > ${1%/*}/.message.md.swp'
        for panel in (False, True):
            for left, words in ('true', 'saved'), (nano, 'rescued'), (vim, 'saved\n[sh left '):
                with self.subTest(panel=panel, left=left):
                    app = self.app()
                    if panel:
                        app.open_panel('new', 'first')
                    else:
                        app.key('text', 'first')
                    self.ended(app, self.KILLED % left)
                    if panel:
                        app.save_words()
                        self.assertIn('first\n' + words, app.words.load()['text'])
                    else:
                        record = app.record()
                        self.assertEqual(record['draft'], 'first')
                        self.assertTrue(record['cleared'][-1][1].startswith(words), record)
                    folders = list((app.cache_folder()/'edits').iterdir())
                    self.assertEqual([[p.name for p in f.iterdir() if p.name[0] == '.']
                                      for f in folders], [['.message.md.swp']] * (left == vim))
                    if left == vim:
                        self.assertIn(f'left unsaved text in {folders[0]}]', app.record()[
                            'cleared'][-1][1] if not panel else app.words.load()['text'])
                        os.utime(folders[0], (1, 1))
                        app.outside = app.edit_asked = None
                        self.assertEqual(app.edits_folder().parent, folders[0].parent)
                        self.assertFalse(folders[0].exists(), 'a week later')

    def test_an_editor_told_by_the_terminal_is_not_told_again_at_once(self):
        app = self.app()
        app.key('text', 'first')
        ready = self.folder/'ready'
        # As vim: some time to write it, and all is gone with a second signal in it
        self.opens_with(app, f"""trap 'rm -f $1.save; exit 1' TERM
            trap 'printf rescued > $1.save' HUP
            : > {ready}; sleep 30 & wait $!; kill $!; sleep .2 & wait $!; exit 1""")
        self.ask(app)
        self.assertTrue(t3_client.wait_until(ready.exists, 10))
        saved = []
        app.outside['child'].send_signal(signal.SIGHUP)
        with patch.object(t3_outside, 'PATIENCE', 2), \
                patch.object(app, 'save', lambda: saved.append(app.outside['child'].poll())):
            app.end_outside()
        self.assertEqual(app.cleared[-1][1], 'rescued')
        self.assertEqual(saved, [None], 'what there is, before any waiting')

    def test_an_esc_behind_it_is_not_for_the_window(self):
        app = self.app()
        app.key('text', 'x')
        self.opens_with(app, 'true')
        for kind, value in app.keys.feed(b'\x18\x05\x1b'):
            app.key(kind, value)
        app.mind_outside(self.tty)
        self.assertTrue(app.outside)
        self.assertEqual(app.keys.flush(), [])
        app.end_outside()
        # Half a paste is words: the editor opens once the rest is there
        for kind, value in app.keys.feed(b'\x18\x05\x1b[200~more'):
            app.key(kind, value)
        app.mind_outside(self.tty)
        self.assertIsNone(app.outside)
        for kind, value in app.keys.feed(b' of it\x1b[201~'):
            app.key(kind, value)
        app.mind_outside(self.tty)
        self.assertEqual(app.outside['had'], 'xmore of it')
        app.end_outside()

    def test_only_for_the_box_it_was_asked_for(self):
        app = self.app()
        app.key('text', 'here')
        found, app.edits_with = app.edits_with, None
        app.apart = lambda run, done: None
        self.ask(app)
        self.assertIsNone(app.outside)
        app.open(demo_id('codex'))
        self.process(app)
        app.found_editor(found)
        app.mind_outside(self.tty)
        self.assertIsNone(app.outside)
        self.assertTrue(app.edit_asked is None)

    def test_vim_stays_in_its_mode(self):
        for mode, at in ('INSERT', 7), ('NORMAL', 6):
            app = self.app()
            app.editor = t3_vim.Vim('first')
            if mode == 'NORMAL':
                app.key('key', 'esc')
            self.edited(app, 'printf "changed" > $1')
            self.assertEqual((app.editor.text, app.editor.mode, app.editor.at),
                             ('changed', mode, at))
            if mode == 'NORMAL':
                app.key('text', 'u')
                self.assertEqual(app.editor.text, 'first')

    def test_the_list_stays_as_it_was_and_ctrl_e_alone_is_the_end_of_the_line(self):
        app = self.app()
        app.key('text', 'words')
        shown = app.sidebar
        self.ask(app)
        self.assertTrue(app.outside)
        self.assertEqual(app.sidebar, shown)
        app.end_outside()
        app.key('key', 'home')
        app.key('key', 'c-x')
        self.clock += 1.5
        app.key('key', 'c-e')
        app.mind_outside(self.tty)
        self.assertEqual((app.outside, app.editor.at, app.sidebar), (None, 5, not shown))

    def test_not_while_a_thread_is_made_nor_in_what_is_only_read(self):
        app = self.app()
        app.starting = {'launch': {}}
        self.ask(app)
        self.assertIsNone(app.outside)
        self.assertIn('only being made', app.notice)
        app.starting = None
        with patch.object(app, 'only_reads', lambda: True):
            self.ask(app)
        self.assertIsNone(app.outside)

    def test_it_waits_for_an_image_still_being_read(self):
        app, mark = self.app(), chr(t3_images.FIRST)
        app.image_reads[mark] = threading.Event()
        app.key('paste', 'see ')
        app.editor.insert(mark)
        self.ask(app)
        self.assertIsNone(app.outside)
        self.assertFalse(app.safe())
        app.image_read(mark, 'shot.png', '')
        self.edited(app, 'true')
        self.assertEqual(app.editor.text, 'see shot.png')

    def test_what_comes_to_the_box_meanwhile_is_kept(self):
        app = self.app()
        app.key('text', 'mine')
        self.opens_with(app, 'printf "mine, more" > $1')
        self.ask(app)
        self.assertFalse(app.safe() or app.may_attend())
        app.put_back('was not sent')
        app.outside['child'].wait(10)
        self.assertEqual(app.record()['cleared'][-1][1], 'mine, more')
        self.assertEqual(app.record()['draft'], 'was not sent\n\nmine')
        app.mind_outside(self.tty)
        self.assertEqual(app.editor.text, 'mine, more')
        self.assertEqual(app.cleared[-1][1], 'was not sent\n\nmine')
        self.assertIn('up brings it back', app.notice)

    def test_the_enter_that_closed_it_sends_nothing(self):
        for panel in (False, True):
            app = self.app()
            if panel:
                app.open_panel('new', '')
            app.key('text', 'mine')
            self.edited(app, 'printf "mine, more" > $1')
            app.key('key', 'enter')
            self.assertFalse(app.sending or app.starting)
            self.assertEqual(app.front_box().text, 'mine, more')
            self.assertIn('only just come here', app.notice)

    def test_which_editor(self):
        seen = 'Welcome\ncc-t3-ui:VISUAL=\ncc-t3-ui:EDITOR=sh -e\n%\ncc-t3-ui:PATH=/bin:/usr/bin\n'
        for env, said, want in (
                (dict(VISUAL='sh -x', EDITOR='no'), '', ['sh', '-x']),
                (dict(EDITOR='sh'), '', ['sh']), ({}, seen, ['sh', '-e']),
                (dict(EDITOR='sh'), subprocess.TimeoutExpired('sh', 5, seen.encode()), ['sh', '-e']),
                (dict(VISUAL='/no/such -w'), '', '/no/such is not there'),
                (dict(VISUAL='sh "'), '', 'cannot be read')):
            with self.subTest(env=env, said=said):
                late = isinstance(said, Exception)
                if late:
                    env = dict(PATH='/nowhere')
                run = Mock(side_effect=said) if late else \
                    Mock(return_value=Mock(stdout=said.encode()))
                with patch.dict(os.environ, {'PATH': os.environ['PATH'], **env}, clear=True), \
                        patch.object(t3_outside.subprocess, 'run', run):
                    if isinstance(want, str):
                        with self.assertRaisesRegex(t3_client.T3Error, want):
                            t3_outside.own_editor()
                    else:
                        self.assertEqual(t3_outside.own_editor()[0], want)


class Approving(Pointer):
    COMMAND = 'git push --force origin main && rm -rf "$HOME/x  y" ' + \
        ' '.join(f'--flag-{n}=value' for n in range(60)) + ' # THE END'

    def asking(self, words, h, w):
        app = self.app('permission')
        for item in app.thread.turnItems.values():
            if item['type'] == 'approval_request':
                item['prompt'] = words
        return app, self.paint(app, h, w)

    def test_a_long_command_is_read_to_its_end(self):
        for h, w in ((40, 100), (24, 60), (16, 40), (12, 100)):
            app, rows = self.asking(self.COMMAND, h, w)
            seen, last = [], None
            for _ in range(80):
                text = '\n'.join(rows)
                self.assertIn('1. Allow once', text)
                end = next(i for i, r in enumerate(rows) if '1. Allow once' in r)
                seen += [r[2:].strip() for r in rows[1:end]]
                if text == last:
                    break
                last = text
                app.key('key', 'pgdn')
                rows = self.paint(app, h, w)
            got = ' '.join(seen)
            for word in self.COMMAND.replace('"', ' ').split():
                self.assertIn(word, got, (h, w))
            self.assertEqual(app.thread.pending()[0][0]['status'], 'pending')

    def test_the_command_is_shown_whatever_t3_says(self):
        for said, want in ((None, 'rm  -rf x'), ('rm  -r…', 'rm  -rf x'),
                           ('Bash: rm  -rf x', 'Bash: rm  -rf x'),
                           ('Clean up', 'Clean up\n\nrm  -rf x')):
            app, _ = self.asking(said, 40, 100)
            request = next(iter(app.thread.runtimeRequests.values()))
            self.assertEqual(app.ask()[2][0]['question'], said or request['kind'])
            request['nativeRequestRef'] = dict(nativeId='tool')
            app.thread.turnItems['c'] = dict(id='c', type='command_execution', input='rm  -rf x',
                                             nativeItemRef=dict(nativeId='tool'))
            self.assertEqual(app.ask()[2][0]['question'], want)

    def test_its_lines_are_kept_and_it_copies_whole(self):
        words = 'cd /x &&\n\tmake all\n' + 'word ' * 40 + 'end'
        app, rows = self.asking(words, 50, 60)
        start = next(i for i, r in enumerate(rows) if 'cd /x &&' in r)
        end = next(i for i, r in enumerate(rows) if r.endswith('end'))
        app.pressed = None
        got = self.mouse(app, ('press', (0, start)), ('drag', (59, end)), ('release', (59, end)))
        self.assertEqual(got, words)

    def test_a_long_warning_is_under_its_choice(self):
        app, _ = self.asking('ls', 40, 60)
        for item in app.thread.turnItems.values():
            if item['type'] == 'approval_request':
                item['options'] = [dict(label='Yes', decision='accept', warning='risky ' * 20 +
                                        'very')]
        text = '\n'.join(self.paint(app, 40, 60))
        self.assertNotIn('…', text.split('1. Yes')[1].split('tab to answer')[0])
        self.assertIn('very', text)

    def test_expanded_history_shows_all_of_it(self):
        item = dict(type='approval_request', prompt=self.COMMAND, status='resolved')
        for w in (50, 110):
            self.assertEqual(ANSI.sub('', ''.join(draw(item, w, False))).count('THE END'), 0)
            self.assertEqual(ANSI.sub('', ''.join(draw(item, w, True))).count('THE END'), 1)
            tool = dict(type='command_execution', input=self.COMMAND, status='completed')
            self.assertEqual(ANSI.sub('', ''.join(draw(tool, w, True))).count('THE END'), 1)


    def allowing(self, words, h, w):
        app, _ = self.asking(words, h, w)
        app.reply = Mock()
        app.key('key', 'tab')
        self.assertIsNotNone(app.focus)
        return app, self.paint(app, h, w)

    def refused(self, app):
        for keys in ('1', '2', ('up', 'up', 'enter')):
            for key in keys:
                app.key('text' if len(key) == 1 else 'key', key)
            app.reply.assert_not_called()
            self.assertEqual(app.notice, t3_ui.UNREAD)
            app.move_to(0)

    def test_nothing_is_allowed_before_all_of_it_was_on_the_screen(self):
        for h, w in ((24, 60), (16, 40), (12, 100)):
            for step in (('key', 'pgdn'), ('wheel', 1)):
                app, rows = self.allowing(self.COMMAND, h, w)
                pages, top = 0, (app.top, app.follow)
                while app.unread(app.had[0]):
                    self.assertNotIn('THE END', ' '.join(' '.join(rows).split()))
                    self.assertIn('pgdn for more', '\n'.join(rows))
                    self.assertIn('pgdn', rows[-1])
                    self.refused(app)
                    app.key(*step)
                    rows, pages = self.paint(app, h, w), pages + 1
                    self.assertLess(pages, 200)
                self.assertGreater(pages, 0)
                rows = self.paint(app, h, w)
                self.assertIn('↑↓ to move · enter to select'[:w - 3], rows[-1])
                self.assertIn('THE END', ' '.join(' '.join(rows).split()))
                self.assertEqual((app.top[1:], app.follow), (top[0][1:], top[1]))
                self.assertNotIn('pgdn for more', '\n'.join(self.paint(app, h, w)))
                app.key('text', '1')
                app.reply.assert_called_once_with(decision='accept')

    def test_it_can_be_declined_unread_and_a_short_one_allowed_at_once(self):
        app, _ = self.allowing(self.COMMAND, 24, 60)
        app.key('text', '3')
        app.reply.assert_called_once_with(decision='decline')
        app, rows = self.allowing('ls -la', 24, 60)
        self.assertNotIn('pgdn', '\n'.join(rows))
        app.key('text', '1')
        app.reply.assert_called_once_with(decision='accept')

    def test_keys_read_together_skip_nothing(self):
        app, rows = self.allowing(self.COMMAND, 16, 40)
        for _ in range(50):
            app.key('key', 'pgdn')
        self.refused(app)
        seen = [r[2:].strip() for r in rows]
        while app.unread(app.had[0]):
            app.key('key', 'pgdn')
            app.key('key', 'pgdn')
            seen += [r[2:].strip() for r in self.paint(app, 16, 40)]
        for word in self.COMMAND.replace('"', ' ').split():
            self.assertIn(word, ' '.join(seen))

    def test_another_width_halfway_skips_nothing(self):
        app, rows = self.allowing(self.COMMAND, 16, 90)
        seen, sizes = [], [(16, 40), (20, 110), (14, 50), (16, 90), (12, 100), (30, 34)]
        for n in range(200):
            seen += [r[2:].strip() for r in rows]
            if not app.unread(app.had[0]):
                break
            self.refused(app)
            app.key('key', 'pgdn')
            seen += [r[2:].strip() for r in self.paint(app, *app.size)]
            rows = self.paint(app, *sizes[n % len(sizes)])
        for word in self.COMMAND.replace('"', ' ').split():
            self.assertIn(word, ' '.join(seen))
        app.key('text', '1')
        app.reply.assert_called_once_with(decision='accept')

    def test_what_a_small_window_or_another_screen_hid_is_unread(self):
        app, _ = self.asking('echo hello world', 5, 60)
        app.reply = Mock()
        app.key('key', 'tab')
        app.size = 40, 100
        self.refused(app)
        self.paint(app, 40, 100)
        app.key('text', '1')
        app.reply.assert_called_once_with(decision='accept')
        for name, value in dict(help=True, show_mail=True, picker=True,
                                search=dict(filter=Editor(), at=0, texts=['x'])).items():
            app = self.app('permission')
            setattr(app, name, value)
            self.paint(app, 40, 100)
            self.assertIsNone(app.had[0], name)

    def test_a_command_that_comes_after_its_question_has_to_be_seen(self):
        app, _ = self.allowing('Clean up', 24, 60)
        request = next(iter(app.thread.runtimeRequests.values()))
        request['nativeRequestRef'] = dict(nativeId='tool')
        app.thread.turnItems['c'] = dict(id='c', type='command_execution', input='rm -rf x',
                                         nativeItemRef=dict(nativeId='tool'))
        self.refused(app)
        self.assertIn('rm -rf x', '\n'.join(self.paint(app, 24, 60)))
        app.key('text', '1')
        app.reply.assert_called_once_with(decision='accept')

    def test_a_choice_that_does_not_fit_is_not_taken(self):
        app, _ = self.allowing('ls', 14, 40)
        for item in app.thread.turnItems.values():
            if item['type'] == 'approval_request':
                item['options'] = [
                    dict(label='Always allow ' + 'word ' * 90 + 'LAST', decision='always'),
                    dict(label='No', decision='decline')]
        self.assertNotIn('LAST', '\n'.join(self.paint(app, 14, 40)))
        app.key('text', '1')
        app.reply.assert_not_called()
        self.assertIn('too small', app.notice)
        self.assertIn('LAST', '\n'.join(self.paint(app, 40, 100)))
        app.key('text', '1')
        app.reply.assert_called_once_with(decision='always')


class ServerAsks(Pointer):
    """A request as T3 sends it, seen 24 Dec with Codex, and what may stand in it"""
    RENAME = dict(requestKind='mcp-elicitation', appName='t3-code', options=[
        dict(decision='cancel', label='Cancel'), dict(decision='decline', label='Decline'),
        dict(decision='acceptForSession', label='Always allow this session'),
        dict(decision='acceptAlways', label='Always allow in this project', scope='project'),
        dict(decision='accept', label='Approve')],
        prompt='Allow the t3-code MCP server to run tool "t3_thread_update"?')

    def asked(self, able=dict(type='live'), kind='mcp-elicitation', h=40, w=100, **item):
        app = self.app('permission')
        self.request = next(iter(app.thread.runtimeRequests.values()))
        self.request.update(kind=kind, responseCapability=able)
        self.item = next(i for i in app.thread.turnItems.values()
                         if i['type'] == 'approval_request')
        self.item.update(item)
        app.reply = Mock()
        return app, '\n'.join(self.paint(app, h, w))

    def test_what_allows_comes_first(self):
        app, text = self.asked(**self.RENAME)
        for want in ('Permission · MCP server t3-code', 'run tool "t3_thread_update"?',
                     '1. Approve', '2. Always allow this session',
                     '3. Always allow in this project', '4. Decline', '5. Cancel'):
            self.assertIn(want, text)
        for key, decision in (('1', 'accept'), ('3', 'acceptAlways'), ('4', 'decline'),
                              ('5', 'cancel')):
            app, _ = self.asked(**self.RENAME)
            app.enter_focus()
            self.paint(app, 40, 100)
            app.key('text', key)
            app.reply.assert_called_once_with(decision=decision)

    def test_the_call_is_shown_when_it_is_sure_which(self):
        call = dict(type='dynamic_tool', toolName='t3-code.t3_thread_update', status='running',
                    input=dict(action='rename', title='New\x1b[2J name', tags=['a']))
        for calls, shown in ((1, True), (2, False)):
            app, _ = self.asked(**self.RENAME)
            for n in range(calls):
                app.thread.turnItems[n] = dict(call, id=n, ordinal=99 + n,
                                               runId=self.item.get('runId'))
            app.thread.turnItems['other'] = dict(call, id='other', ordinal=98, toolName='t3-code.x',
                                                 input=dict(wrong='one'))
            text = '\n'.join(self.paint(app, 40, 100))
            for want in 'action: rename', 'title: New name', 'tags: ["a"]':
                self.assertEqual(want in text, shown, (calls, want))
            self.assertNotIn('wrong', app.ask()[2][0]['question'])

    def test_the_arguments_of_another_call_are_never_shown(self):
        call = dict(type='dynamic_tool', toolName='t3-code.t3_thread_update', status='running')
        other = dict(call, id=2, ordinal=98, input=dict(title='another'))
        for mine, run in ((dict(call, id=1, ordinal=99, input=None, runId='now'), 'now'), (None, 'old')):
            app, _ = self.asked(**self.RENAME, runId='now')
            app.thread.turnItems[2] = dict(other, runId=run)
            if mine:
                app.thread.turnItems[1] = mine
            self.assertNotIn('another', app.ask()[2][0]['question'])
        app.thread.turnItems[2] = dict(other, runId='now', input=dict(title='one\ntags: two'))
        self.assertIn('title: one\n  tags: two', app.ask()[2][0]['question'])

    def test_push_hooks_are_listed(self):
        _, text = self.asked(
            requestKind='mcp-elicitation', prompt='Push main and run this repository\'s hooks (…)?',
            options=self.RENAME['options'][:2] + self.RENAME['options'][-1:],
            pushHooks=dict(branch='main', files=['.githooks/pre-push'],
                           commands=[dict(name='lint', command='npm run "lint"')]))
        for want in ('Permission · Push hooks', 'Branch: main', 'Hook file: .githooks/pre-push',
                     'Configured hook lint: npm run "lint"', '3. Cancel'):
            self.assertIn(want, text)

    def test_one_that_cannot_be_answered_here_says_where(self):
        for able, kind, want in (
                (dict(type='live'), 'auth_refresh', "Open this thread in T3's own app"),
                (dict(type='not_resumable', reason='The provider is gone.'), 'mcp-elicitation',
                 'esc stops the turn: The provider is gone.')):
            app, text = self.asked(able, kind)
            self.assertIn(want, text)
            app.key('key', 'tab')
            self.assertIsNone(app.focus)
            self.assertIn(want, app.notice)

    def test_the_change_to_a_file_has_to_be_seen(self):
        diff = '--- a\n+++ b\n@@ -1 +1 @@\n-two\n' + ''.join(f'+line {n}\n' for n in range(60)) + '+LAST'
        app, _ = self.asked(kind='file-change', requestKind='file-change', prompt='update notes.txt')
        self.request['nativeRequestRef'] = dict(nativeId='tool')
        change = app.thread.turnItems['c'] = dict(id='c', type='file_change', fileName='notes.txt',
                                                  status='running', ordinal=99,
                                                  nativeItemRef=dict(nativeId='tool'))
        app.whole = lambda item: item
        self.assertEqual(app.ask()[2][0]['question'], 'update notes.txt')
        app.whole = lambda item: dict(item, diffStr=diff) if item is change else item
        rows = app.frame(24, 80)
        self.assertTrue(any(f'{t3_ui.RED}-two' in r for r in rows))
        app.enter_focus()
        self.paint(app, 24, 80)
        app.key('text', '1')
        app.reply.assert_not_called()
        for _ in range(12):
            app.key('key', 'pgdn')
            text = '\n'.join(self.paint(app, 24, 80))
        self.assertIn('+LAST', text)
        app.key('text', '1')
        app.reply.assert_called_once_with(decision='accept')


class Shortcuts(Pointer):
    TITLE = 'cc-t3-ui'

    def shows(self, app, h=35, w=120):
        rows = self.paint(app, h, w)
        self.assertEqual(rows[0].strip() == self.TITLE, app.help)
        return app.help

    def test_a_question_mark_in_an_empty_box(self):
        app = self.app()
        for closes in (('text', '?'), ('text', ' '), ('key', 'esc'), ('key', 'enter')):
            app.key('text', '?')
            self.assertTrue(self.shows(app))
            app.key(*closes)
            self.assertFalse(self.shows(app), closes)
            self.assertEqual(app.editor.text, '')
        app.key('text', 'why')
        app.key('text', '?')
        self.assertEqual((app.editor.text, self.shows(app)), ('why?', False))
        for kind, value in (('text', '?what'), ('paste', '?')):
            app.editor.set('')
            app.key(kind, value)
            self.assertEqual((app.editor.text, self.shows(app)), (value, False))

    def test_what_is_typed_over_them_is_kept(self):
        for wait, want in ((0, '?what'), (2, 'what')):
            app = self.app()
            app.key('text', '?')
            app.help_at -= wait
            for ch in 'what':
                app.key('text', ch)
            self.assertEqual((app.editor.text, self.shows(app)), (want, False))
        app = self.app()
        app.key('text', '?')
        app.key('paste', 'pasted')
        self.assertEqual((app.editor.text, self.shows(app)), ('pasted', False))
        # Keys read together come as one text
        for kind in ('text', 'paste'):
            app = self.app()
            app.key('text', '?')
            app.key(kind, 'up')
            self.assertIn('up', app.editor.text)
            self.assertFalse(self.shows(app))

    def test_vim(self):
        app = self.app()
        app.editor = t3_vim.Vim()
        app.key('text', '?')
        self.assertTrue(self.shows(app))
        app.key('key', 'esc')
        self.assertEqual((self.shows(app), app.editor.mode), (False, 'INSERT'))
        app.key('text', 'a?b')
        app.key('key', 'esc')
        app.key('text', '?')
        self.assertTrue(self.shows(app))
        app.key('text', 'x')
        self.assertEqual((app.editor.text, self.shows(app)), ('a?b', False))
        for ch in '0f?x':
            app.key('text', ch)
        self.assertEqual((app.editor.text, self.shows(app)), ('ab', False))

    def test_the_box_of_a_new_thread(self):
        for vim in (False, True):
            app = self.app()
            app.open_panel('new')
            if vim:
                app.panel['text'] = t3_vim.Vim()
            app.key('text', '?')
            self.assertTrue(self.shows(app))
            app.key('key', 'esc')
            self.assertFalse(self.shows(app))
            self.assertEqual(app.panel['text'].text, '')
            app.key('text', 'so')
            app.key('text', '?')
            self.assertEqual((app.panel['text'].text, self.shows(app)), ('so?', False))
            if vim:
                app.key('key', 'esc')
                app.key('text', '?')
                self.assertTrue(self.shows(app))
                app.key('text', 'x')
                self.assertEqual(app.panel['text'].text, 'so?')

    def test_elsewhere_it_is_a_letter(self):
        app = self.app()
        app.key('key', 'c-p')
        app.key('text', '?')
        self.assertEqual((app.filter.text, app.help), ('?', False))
        app = self.app()
        app.start_search()
        app.key('text', '?')
        self.assertEqual((app.search['filter'].text, app.help), ('?', False))
        app = self.app()
        app.open_panel('new')
        app.enter_field('model')
        app.key('text', '?')
        self.assertEqual((app.panel['filter'].text, app.help), ('?', False))
        app = self.app('permission')
        request, item = app.thread.pending()[0]
        request['kind'] = 'user_input'
        item['questions'] = [dict(id='q', question='Which?', options=[dict(label='Red')])]
        app.key('key', 'tab')
        app.key('key', 'down')
        app.key('text', '?')
        self.assertEqual((app.focus['typing'].text, app.help), ('?', False))

    def test_all_of_it_can_be_read(self):
        app = self.app()
        app.key('text', '?')
        for step in (('key', 'pgdn'), ('wheel', 1), ('key', 'down')):
            app.help_top, seen = 0, []
            for _ in range(200):
                rows = self.paint(app, 12, 70)
                self.assertIn('any key goes back', rows[-1])
                seen += rows[:-1]
                app.key(*step)
            for row in markdown(t3_ui.HELP, 68):
                self.assertIn(ANSI.sub('', ' ' + row), seen)
        app.key('key', 'esc')
        self.assertEqual((app.help, app.help_top), (False, 0))


class Clicking(Pointer):
    TEXTS = ('one line', '', 'wrapped ' * 40 + 'end', 'first\n\nthird line\n', '日本語 の 指輪 ' * 15,
             '\ttab\tand日本', 'e\u0301a\u0308 👩\u200d👧 🇬🇧🇫🇷 👍🏽 ok', 'x' * 300)

    def boxes(self):
        """(an app, its kind of vim, whether it is a new thread's)"""
        for vim in (None, 'INSERT', 'NORMAL'):
            for new in (False, True):
                app = self.app()
                if new:
                    app.open_panel('new')
                yield app, vim, new

    def fill(self, app, vim, new, text):
        e = t3_vim.Vim(text) if vim else Editor(text)
        if vim == 'NORMAL':
            e._normal()
        if new:
            app.panel['text'] = e
        else:
            app.editor = e
        return e

    def test_the_cursor_goes_to_every_cell(self):
        for app, vim, new in self.boxes():
            for text in self.TEXTS:
                e = self.fill(app, vim, new, text)
                self.paint(app, 40, 44)
                (box, _, places, start), top = app.boxed, app.box_y
                draw_box = app.panel_box if new else app.composer
                for n in range(len(box)):
                    a, b = places[n + start]
                    for x in range(0, 44, 1 if len(text) < 60 else 3):
                        self.click(app, x, top + n)
                        now, (y, at) = draw_box(40, 44)
                        self.assertEqual((now, y), (box, n), (text, x))
                        self.assertTrue(a <= e.at <= b, (text, x, e.at))
                        line = width(e.shown(a, b))
                        if x - 2 < line:
                            # On the very character, also from its second half
                            size = max(width(e.shown(e.at, t3_input.after(text, e.at))), 1)
                            self.assertTrue(at <= max(x, 2) < at + size, (text, x, at))
                        else:
                            self.assertGreaterEqual(at + 2, min(line + 2, 44) - (vim is not None))
                self.assertEqual(e.text, text)

    def test_typing_goes_on_there(self):
        app = self.app()
        app.editor.set('one three')
        self.paint(app)
        self.click(app, 6, app.box_y)
        app.key('text', 'two ')
        self.assertEqual(app.editor.text, 'one two three')
        self.paint(app)
        self.click(app, 90, app.box_y)
        app.key('text', '!')
        self.assertEqual(app.editor.text, 'one two three!')

    def test_beside_the_thread_list(self):
        app = self.app()
        app.editor.set('one three')
        app.sidebar = True
        self.paint(app, 35, 130)
        self.assertTrue(app.inset)
        self.click(app, app.inset + 6, app.box_y)
        self.assertEqual(app.editor.at, 4)
        self.click(app, 3, app.box_y)
        self.assertEqual(app.editor.at, 4)

    def test_a_long_draft_stays_where_it_is(self):
        app = self.app()
        app.editor.set('\n'.join(f'line {n} word{n}' for n in range(60)))
        rows = self.paint(app, 30, 60)
        self.assertIn('line 59 word59', rows[-3])
        y = app.box_y + 1
        said = rows[y].split()[-1]
        moves = ('press', (12, y)), ('release', (12, y))
        self.assertIsNone(self.mouse(app, *moves))
        self.assertEqual(self.paint(app, 30, 60)[app.box_y:-1], rows[app.box_y:-1])
        self.assertEqual(self.mouse(app, *moves), said)
        for _ in range(3):
            app.key('key', 'up')
        self.assertNotIn(said, self.paint(app, 30, 60)[-3])
        self.assertEqual(app.cursor[0], app.box_y)

    def test_a_drag_still_selects(self):
        for app, vim, new in self.boxes():
            e = self.fill(app, vim, new, 'one two three')
            self.paint(app)
            at, y = e.at, app.box_y
            got = self.mouse(app, ('press', (6, y)), ('drag', (8, y)), ('release', (8, y)))
            self.assertEqual((got, e.at, e.text), ('two', at, 'one two three'))

    def test_vim(self):
        app = self.app()
        e = self.fill(app, 'NORMAL', False, 'one two three')
        self.paint(app)
        for ch in '0v':
            app.key('text', ch)
        self.click(app, 6, app.box_y)
        self.assertEqual((e.mode, e.at), ('NORMAL', 4))
        for ch in 'dw':
            app.key('text', ch)
        self.assertEqual(e.text, 'one three')
        app.key('text', 'd')
        self.paint(app)
        self.click(app, 2, app.box_y)
        app.key('text', 'w')
        self.assertEqual((e.text, e.at), ('one three', 4))

    def test_it_leaves_a_question_for_the_draft_and_answers_nothing(self):
        app = self.app('permission')
        app.answer = Mock()
        app.editor.set('a draft')
        app.key('key', 'tab')
        self.assertIsNotNone(app.focus)
        self.paint(app)
        self.click(app, 4, app.box_y)
        self.assertEqual((app.focus, app.editor.at), (None, 2))
        app.answer.assert_not_called()

    def test_no_box_no_click(self):
        for name, value in dict(help=True, picker=True, addressing=None, show_mail=True,
                                search=dict(filter=Editor(), at=0, texts=['x'])).items():
            app = self.app()
            if name == 'addressing':
                app.key('text', '@')
            else:
                setattr(app, name, value)
            app.editor.set('a draft')
            self.paint(app)
            for y in range(35):
                self.click(app, 3, y)
            self.assertEqual(app.editor.at, 7, name)


class Meant(Pointer):
    """A message typed while something is asked must never answer it"""
    SENTENCE = '1. fix 2 bugs and 1 typo'

    def asked(self, kind='permission', text=''):
        app = self.app('permission')
        request, item = app.thread.pending()[0]
        if kind == 'multi':
            request['kind'] = 'user_input'
            item['questions'] = [dict(id='q', question='Which?', multiSelect=True, options=[
                dict(label=x) for x in ('Red', 'Blue', 'Green')])]
        app.editor.set(text)
        app.answer, app.submit = Mock(), Mock()
        app.size = 40, 100
        return app

    def later(self, app, after=1.0, typing=False):
        """The UI's loop, this long after the last key and the question's arrival"""
        now = time.monotonic()
        app.attend(now, typing)
        app.attend(now + after, typing)
        return app.focus

    def test_it_takes_the_keyboard_only_over_an_empty_box_and_quiet_fingers(self):
        for kind in ('permission', 'multi'):
            self.assertIsNone(self.later(self.asked(kind), .6))
            self.assertIsNotNone(self.later(self.asked(kind)))
            self.assertIsNone(self.later(self.asked(kind), typing=True))
            self.assertIsNone(self.later(self.asked(kind, 'draft'), 60))
            for name, value in dict(recipient={}, picker=1, help=1, panel={}, search={}, sel={},
                                    show_mail=1, review=1, posting=1, starting={}, frozen=[],
                                    identity=[], addressing=1).items():
                app = self.asked(kind)
                was = getattr(app, name)
                setattr(app, name, value or {'x': 1} if value != [] else value)
                self.assertIsNone(self.later(app, 60), name)
                setattr(app, name, was)
                self.assertIsNotNone(self.later(app), name)

    def test_keys_as_it_pops_up_are_a_message(self):
        for keys in (['enter'], ['1'], ['1', 'enter'], ['down', 'enter'], ['y', 'enter'], ['2', '3']):
            app = self.asked()
            app.attend(time.monotonic())
            self.typing(app, *keys)
            app.answer.assert_not_called()
            self.assertIsNone(app.focus)
        # A key starts the wait again
        app = self.asked()
        app.attend(time.monotonic() - 9)
        self.typing(app, 'left')
        app.attend(time.monotonic() + .5)
        self.assertIsNone(app.focus)
        app.attend(time.monotonic() + .8)
        self.assertIsNotNone(app.focus)

    def test_a_digit_or_enter_answers_at_once(self):
        for n in range(1, 4):
            for keys in ([str(n)], ['down'] * (n - 1) + ['enter'], ['j'] * (n - 1) + ['enter']):
                app = self.asked()
                self.later(app)
                self.typing(app, *keys)
                app.answer.assert_called_once()
                self.assertEqual(app.answer.call_args[0][1],
                                 app.ask()[2][0]['options'][n - 1]['value'])
                self.assertEqual(app.editor.text, '')
        for key in ('0', '4', '9', ' ', 'm-enter', 'c-enter'):
            app = self.asked()
            self.later(app)
            self.typing(app, key)
            app.answer.assert_not_called()
            self.assertEqual((app.editor.text, app.focus['at']), ('', 0), key)

    def test_a_letter_starts_a_message_and_nothing_answers_until_it_is_gone(self):
        for words in ('no 1 2', 'just 1', 'kk 2', 'jx 1'):
            app = self.asked()
            self.later(app)
            self.typing(app, *words, 'enter')
            self.assertEqual((app.editor.text, app.focus), (words, None))
            app.answer.assert_not_called()
            app.submit.assert_called_once()
            self.assertIsNone(self.later(app, 60))
            self.typing(app, 'c-c')
            self.assertIsNotNone(self.later(app))
        app = self.asked()
        self.later(app)
        app.key('paste', '1')
        self.assertEqual(app.editor.text, '1')
        app.answer.assert_not_called()

    def test_a_double_enter_does_not_answer_the_next_one(self):
        app = self.asked()
        self.later(app)
        self.typing(app, 'enter')
        app.answer.assert_called_once()
        request, item = app.thread.pending()[0]
        after = dict(request, id='second')
        app.thread.pending = lambda: [(after, item)]
        app.on_t3(app.stream(app.thread), dict(kind='nothing'))
        app.attend(time.monotonic())
        self.typing(app, 'enter', 'enter')
        app.answer.assert_called_once()
        self.assertEqual(self.later(app)['id'], 'second')

    def declining(self, text='', able=True):
        app = self.asked(text=text)
        app.ask()[0]['responseCapability'] = {'type': 'live', 'supportsFeedback': able}
        app.reply = Mock()
        del app.answer
        self.paint(app, 40, 100)
        self.later(app)
        return app

    def test_a_decline_can_say_what_to_do_instead(self):
        app = self.declining()
        self.typing(app, 'up')
        self.assertIn('tab to say why', '\n'.join(self.plain(app)))
        self.typing(app, 'tab')
        self.assertIn('❯ 3. Decline, and say what to do differently', '\n'.join(self.plain(app)))
        self.typing(app, *'use j 1', 'm-enter', *'or 2')
        rows = '\n'.join(self.plain(app))
        self.assertIn('❯ 3. Decline, use j 1', rows)
        app.reply.assert_not_called()
        self.typing(app, 'enter')
        app.reply.assert_called_once_with(decision='decline', feedback='use j 1\nor 2')

    def test_words_for_a_decline_never_go_with_a_yes(self):
        app = self.declining()
        self.typing(app, 'up', 'tab', *'not here', 'up')
        self.assertIn('  3. Decline, not here', '\n'.join(self.plain(app)))
        # 3 is where the words are, so it goes there first
        self.typing(app, '3')
        app.reply.assert_not_called()
        self.assertEqual(app.focus['typing'].text, 'not here')
        self.typing(app, 'tab')
        self.assertIsNone(app.focus)
        self.typing(app, 'tab', '3', 'up', 'up', 'enter')
        app.reply.assert_called_once_with(decision='accept')

    def test_a_decline_without_words(self):
        for keys in ('3', ['up', 'enter'], ['up', 'tab', 'enter'], ['up', 'tab', ' ', 'enter'],
                     ['up', 'tab', 'x', 'c-c', 'enter']):
            app = self.declining()
            self.typing(app, *keys)
            app.reply.assert_called_once_with(decision='decline')

    def test_no_words_where_t3_would_refuse_them(self):
        app = self.declining(able=False)
        self.typing(app, 'up')
        self.assertNotIn('say why', '\n'.join(self.plain(app)))
        self.typing(app, 'tab')
        self.assertIsNone(app.focus)
        app = self.declining()
        self.typing(app, 'tab', *'1')
        self.assertEqual((app.focus, app.editor.text), (None, '1'))

    def test_words_for_a_decline_fit(self):
        for h, w in ((40, 100), (24, 40), (12, 40)):
            app = self.declining()
            app.size = h, w
            self.typing(app, 'up', 'tab', *'use the other folder for this, and ask me first')
            rows = self.plain(app, h, w)
            self.assertLessEqual(len(rows), h)
            self.assertTrue(all(width(r) <= w for r in rows), rows)
            self.assertIn('first', '\n'.join(rows))

    def test_tab_is_the_way_to_the_box_and_back(self):
        app = self.asked()
        self.later(app)
        self.typing(app, 'tab', '1')
        self.assertEqual((app.editor.text, app.focus), ('1', None))
        self.typing(app, 'c-c')
        self.assertIsNone(self.later(app, 60))
        self.assertIn('tab to answer', '\n'.join(self.plain(app)))
        self.typing(app, 'tab', '1')
        app.answer.assert_called_once()

    def test_keys_of_the_ui_still_work_at_a_question(self):
        app = self.asked()
        self.later(app)
        self.typing(app, 'c-o')
        self.assertTrue(app.expanded)
        self.typing(app, 'c-d')
        self.assertFalse(app.running)
        app = self.asked('multi')
        self.later(app)
        self.typing(app, '4', 'c-d')
        self.assertFalse(app.running)

    def test_esc_stops_only_the_second_time(self):
        app = self.asked()
        app.do = Mock()
        app.thread.active = lambda: {'id': 'run'}
        self.later(app)
        self.typing(app, 'esc')
        app.do.assert_not_called()
        self.assertIsNotNone(app.focus)
        self.typing(app, 'esc')
        app.do.assert_called_once()

    def test_the_box_gives_way_and_comes_back(self):
        for kind in ('permission', 'multi'):
            for h, w in ((40, 100), (24, 80), (12, 40), (6, 30)):
                app = self.asked(kind)
                app.attend(time.monotonic())
                self.assertIn('❯ Mess', '\n'.join(self.plain(app, h, w)))
                self.later(app)
                rows = self.plain(app, h, w)
                self.assertNotIn('❯ Mess', '\n'.join(rows))
                self.assertLessEqual(len(rows), h)
                app.leave_focus('text', 'x')
                self.assertIn('❯ x', '\n'.join(self.plain(app, h, w)))

    def typing(self, app, *keys):
        for key in keys:
            app.key(*(('text', key) if len(key) == 1 else ('key', key)))

    def test_a_sentence_goes_to_the_box(self):
        for text in (self.SENTENCE, '2 files are wrong, see point 2', '12 monkeys', '3 2 1', '1,2', '2 1'):
            app = self.asked()
            self.typing(app, *text, 'enter')
            self.assertEqual(app.editor.text, text)
            app.answer.assert_not_called()
            app.submit.assert_called_once()
            self.assertIsNone(app.focus)

    def test_a_number_that_is_no_choice_does_not_answer(self):
        app = self.asked()
        self.typing(app, '1', '2', 'enter')
        app.answer.assert_not_called()
        self.assertEqual(app.editor.text, '12')

    def test_a_paste_after_a_number(self):
        for pasted in ('. fix it', '2'):
            app = self.asked()
            self.typing(app, '1')
            app.key('paste', pasted)
            self.typing(app, 'enter')
            self.assertEqual(app.editor.text, '1' + pasted)
            app.answer.assert_not_called()

    def test_after_tab(self):
        for keys, want in (('x', 'draftx'), ('2x', 'draft2x'), (' ', 'draft '), ('9', 'draft9')):
            app = self.asked(text='draft')
            self.typing(app, 'tab', *keys, 'enter')
            self.assertEqual(app.editor.text, want)
            app.answer.assert_not_called()
        app = self.asked(text='draft')
        self.typing(app, 'tab', '1', '2', 'enter')
        self.assertEqual(app.answer.call_args[0][1], app.ask()[2][0]['options'][1]['value'])
        app = self.asked()
        app.mail_start = Mock()
        app.mail, app.recipient = True, None
        self.typing(app, 'tab', '@')
        app.mail_start.assert_called_once()

    def test_space_marks_where_several_can_be_chosen(self):
        app = self.asked('multi')
        self.typing(app, 'tab', '2', '3', 'enter', ' ', ' ', 'down', 'down', 'down')
        self.assertEqual((app.focus['marked'], app.focus['at']), ({0, 1, 2}, 3))
        self.typing(app, 'up', 'enter')
        self.assertEqual(app.focus['marked'], {0, 1})
        app.answer.assert_not_called()
        self.typing(app, 'down', *'pink 1', 'enter', 'enter')
        self.assertEqual(app.answer.call_args[0][1], ['Red', 'Blue', 'pink 1'])
        app = self.asked('multi')
        self.typing(app, 'tab', 'up', 'enter')
        app.answer.assert_not_called()
        self.assertIn('at least 1', app.notice)
        self.typing(app, 'n', 'o')
        self.assertEqual((app.focus, app.editor.text), (None, 'no'))

    def test_it_goes_after_what_is_in_the_box(self):
        for kind in ('permission', 'multi'):
            app = self.asked(kind, 'the draft ')
            app.editor.at = 3
            self.typing(app, 'tab')
            app.key('paste', 'one\ntwo')
            self.assertEqual(app.editor.text, 'the draft one\ntwo')
            self.assertEqual(app.editor.at, len(app.editor.text))
        app = self.asked('multi')
        app.editor.set('see ')
        self.typing(app, 'tab', *'2 files', 'enter')
        self.assertEqual(app.editor.text, 'see 2 files')
        app.answer.assert_not_called()

    def test_a_half_typed_answer_is_kept(self):
        app = self.asked('multi')
        app.ask()[2][0]['multiSelect'] = False
        self.typing(app, 'tab', '4', *'dark', 'up')
        self.assertIsNone(app.focus['typing'])
        self.assertIn('4. dark', '\n'.join(self.plain(app, 40, 100)))
        self.typing(app, 'down')
        self.assertEqual(app.focus['typing'].text, 'dark')
        self.typing(app, 'x', 'tab')
        self.assertIsNone(app.focus)
        self.typing(app, 'tab')
        self.assertEqual(app.focus['typing'].text, 'darkx')
        self.typing(app, 'enter')
        self.assertEqual(app.answer.call_args[0][1], 'darkx')
        self.typing(app, 'c-u', 'enter')
        self.assertEqual(app.focus['typing'].text, '')
        app.answer.assert_called_once()

    def test_an_answer_that_fails_is_there_again(self):
        app = self.asked('multi')
        app.ask()[2][0]['multiSelect'] = False
        del app.answer
        app.guard = lambda *_: lambda: None
        app.do = lambda run, done: done(OSError('gone'))
        self.typing(app, 'tab', '4', *'dark', 'enter')
        self.assertIsNone(app.focus)
        self.typing(app, 'tab')
        self.assertEqual(app.focus['typing'].text, 'dark')

    def test_nothing_is_answered_that_is_not_on_screen(self):
        for kind in ('permission', 'multi'):
            seen = set()
            for h in range(4, 31):
                for w in (30, 60, 100):
                    for steps in range(4):
                        app = self.asked(kind)
                        app.size = h, w
                        self.typing(app, 'tab', *['down'] * steps)
                        label = app.ask()[2][0]['options'] + [dict(label='Type something')]
                        n = steps % (4 if kind == 'multi' else 3)
                        rows = self.plain(app, h, w)[:h]
                        on = any(f'❯ {n + 1}. ' in r and label[n]['label'][:9] in r
                                 for r in rows)
                        self.typing(app, 'enter')
                        did = app.answer.called or app.focus['marked'] == {n} or \
                            app.focus['at'] == 4
                        self.assertEqual(did, on, (kind, h, w, steps, rows))
                        if not on:
                            self.assertIn('too small', app.notice)
                        seen.add(on)
            self.assertEqual(seen, {True, False})

    def test_with_the_answer_on_its_way(self):
        app = self.asked()
        self.typing(app, 'tab')
        app.focus['sent'] = True
        self.typing(app, *'1. nxt', 'backspace', 'enter')
        app.key('paste', '!')
        self.assertEqual(app.editor.text, '1. nx!')
        app.answer.assert_not_called()
        app.submit.assert_not_called()

    def test_with_the_question_gone(self):
        for start, keys, want in ((['1'], '. fix', '1. fix'), (['tab'], 'ok', 'ok'),
                                  (['tab'], ['1'], '1'), (['tab'], ['enter'], '')):
            app = self.asked()
            self.typing(app, *start)
            app.thread.pending = lambda: []
            app.on_t3(app.stream(app.thread), dict(kind='nothing'))
            app.on_t3(app.stream(app.thread), dict(kind='nothing'))
            self.typing(app, *keys)
            self.assertEqual((app.focus, app.editor.text), (None, want), start)
            app.answer.assert_not_called()

    def test_an_answer_in_words_outlives_its_question(self):
        app = self.asked('multi')
        self.typing(app, 'tab', '4', *'dark')
        app.thread.pending = lambda: []
        app.on_t3(app.stream(app.thread), dict(kind='nothing'))
        self.typing(app, 'enter')
        self.assertEqual((app.focus, app.editor.text), (None, 'dark'))
        app.submit.assert_not_called()


class Form(Sample):
    def form(self):
        app = self.app()
        words = [('Fruit?', ('Apple', 'Pear'), True), ('Size?', ('Small', 'Large'), False)]
        app.thread.runtimeRequests = {'r': dict(id='r', kind='user_input', status='pending',
                                                createdAt='2026-12-24T00:00:00Z')}
        app.thread.turnItems['q'] = dict(
            id='q', type='user_input_request', requestId='r', ordinal=999, questions=[
                dict(id=q, question=q, multiSelect=many, options=[
                    dict(label=o, description=o) for o in options])
                for q, options, many in words])
        app.sent, app.jobs = [], None
        app.client.command = lambda kind, **f: app.sent.append(f)
        return app

    def press(self, app, *keys):
        for k in keys:
            app.key('text' if len(k) == 1 else 'key', k)
        return '\n'.join(self.plain(app))

    def test_words_come_back_too(self):
        app = self.form()
        self.press(app, 'tab', 'down', 'down', *'fig', 'tab')
        self.assertIn('❯ 3. [✓] fig', self.press(app, 'tab'))
        self.assertIn('Size?', self.press(app, 'enter', 'enter'))
        self.assertIn('❯    Next', self.press(app, 's-tab'))
        self.assertIn('Fruit?', self.press(app, 'left', 's-tab'))
        self.assertEqual(app.focus['answers'], {'Fruit?': ['fig']})
        self.assertIn('❯ 3. [✓] fig', self.press(app, 'up'))

    def test_a_form_is_looked_over_before_it_goes(self):
        app = self.form()
        app.do = lambda run, done: run()
        self.press(app, 'tab', '1', '2')
        self.assertEqual((app.focus['marked'], app.focus['at']), ({0, 1}, 0))
        self.press(app, 'right', '2')
        self.assertEqual((app.focus['index'], app.sent), (2, []))
        text = '\n'.join(self.plain(app))
        self.assertIn('Fruit?: Apple, Pear', text)
        self.assertIn('Size?: Large', text)
        self.assertIn('Large ✓', self.press(app, 'left'))
        self.press(app, 'right', 'enter')
        self.assertEqual(app.sent[0]['answers'], {'Fruit?': ['Apple', 'Pear'], 'Size?': 'Large'})

    def test_a_form_with_a_gap_goes_there_and_not_away(self):
        app = self.form()
        app.do = lambda run, done: run()
        self.press(app, 'tab', '1', 'right', 'right')
        self.assertIn('no answer yet', '\n'.join(self.plain(app)))
        self.press(app, 'right', 'enter')
        self.assertEqual((app.sent, app.focus['index']), ([], 1))
        self.press(app, 'left', '1', 'right', '1')
        self.press(app, '1')
        self.assertEqual((app.sent, app.focus['index']), ([], 0))
        app.interrupt = Mock()
        self.press(app, '2', 'right', '2', '2')
        app.interrupt.assert_called_once()
        self.assertEqual(app.sent, [])

    def again(self, app):
        """Another UI on the same thread, from the file the first one left"""
        saved = json.loads(json.dumps(app.record()))
        self.assertEqual(saved, app.record())
        new = self.form()
        new.put_up(new.thread, new.drafts, saved)
        return new

    def test_a_form_half_filled_outlives_the_ui(self):
        app = self.form()
        self.press(app, 'tab', 'down', 'down', *'fig', 'enter', 'enter', 'down')
        app = self.again(app)
        text = self.press(app, 'tab')
        self.assertIn('Size?', text)
        self.assertIn('❯ 2. Large', text)
        self.assertEqual(app.focus['answers'], {'Fruit?': ['fig']})
        self.assertIn('[✓] fig', self.press(app, 's-tab'))
        self.press(app, 'up', 'up', ' ')
        self.assertIn('[✓] Pear', self.press(self.again(app), 'tab'))

    def test_words_half_typed_outlive_the_ui_and_go_with_the_question(self):
        app = self.form()
        self.press(app, 'tab', 'down', 'down', *'half an answer')
        self.assertIn('❯ 3. [✓] half an answer', self.press(self.again(app), 'tab'))
        # Until the thread is here nobody knows what is still open
        new = self.again(app)
        new.thread.loaded = False
        self.assertEqual(new.record()['answers'], app.record()['answers'])
        new.thread.loaded = True
        new.thread.runtimeRequests['r']['status'] = 'resolved'
        self.assertEqual(new.record()['answers'], [])
        del new.sent  # the stand-in from form()
        new.closed_words()
        self.assertEqual([text for _, text in new.cleared], ['half an answer'])

    def test_a_damaged_answer_is_left_out(self):
        app = self.form()
        for bad in ([3], [{}], [{'id': 'r', 'index': 4, 'places': [], 'answers': {}, 'half': []}]):
            app.put_up(app.thread, app.drafts, {'answers': bad})
            self.assertIn('Fruit?', self.press(app, 'tab'))
            app.forms.clear()

    def taken_over(self, first, second):
        """The second window's form, once the first has ended. Each a list of keys"""
        one, two = self.form(), self.form()
        self.press(one, *first)
        self.press(two, *second)
        two.last_key = 0
        del two.sent  # the stand-in from form()
        two.drafts.close()
        two.drafts = Mock(mine=False)
        two.drafts.load.return_value = json.loads(json.dumps(one.record()))
        two.client.subscribe = Mock()
        two.take_drafts()
        return two

    def test_answers_go_to_a_window_that_only_shows_the_question(self):
        two = self.taken_over(['tab', 'down', 'down', *'half an answer'], ['tab'])
        self.assertIn('❯ 3. [✓] half an answer', '\n'.join(self.plain(two)))
        two = self.taken_over(['tab', '2', 'right', 'down'], ['tab', 'down'])
        self.assertEqual((two.focus['index'], two.focus['answers']), (1, {'Fruit?': ['Pear']}))
        self.assertIn('❯ 2. Large', '\n'.join(self.plain(two)))

    def test_answers_in_both_windows_are_both_kept(self):
        two = self.taken_over(['tab', '2', 'right', 'down', 'down', *'huge'],
                              ['tab', 'right', 'down', 'down', *'tiny'])
        self.assertEqual(two.focus['answers'], {'Fruit?': ['Pear']})
        self.assertEqual(two.half['r', 1], 'tiny')
        self.assertEqual([text for _, text in two.cleared], ['huge'])

    def test_nothing_is_taken_over_under_his_fingers(self):
        two = self.form()
        two.drafts.close()
        two.drafts, two.last_key = Mock(mine=False), time.monotonic()
        two.take_drafts()
        two.drafts.take.assert_not_called()

    def test_a_message_started_on_a_form_keeps_it(self):
        app = self.form()
        self.press(app, 'tab', ' ', 'right', 'x')
        self.assertEqual((app.focus, app.editor.text), (None, 'x'))
        self.assertIn('Size?', self.press(app, 'tab'))

    def test_one_being_sent_is_not_sent_twice(self):
        app = self.form()
        app.do = lambda run, done: app.sent.append((run, done))
        self.press(app, 'tab', '1', 'right', '1', 'enter', 'esc', 'tab', 'enter', 'enter')
        (_, done), = app.sent
        done(ValueError('no'))
        self.press(app, 'tab')
        self.assertEqual((app.focus['index'], app.focus['answers']),
                         (2, {'Fruit?': ['Apple'], 'Size?': 'Small'}))
        self.press(app, 'enter')
        self.assertEqual(len(app.sent), 2)

    def test_a_permission_starts_at_its_first_choice(self):
        app = self.app('permission')
        self.assertIn('❯ 2.', self.press(app, 'tab', 'down'))
        self.assertIn('❯ 1.', self.press(app, 'tab', 'tab'))


class Early(Sample):
    def early(self, *keys):
        """Keys while the thread loads, then the thread"""
        app = self.app()
        app.editor.set('')
        t, tid = app.thread, app.thread.id
        app.thread = type(t)(tid)
        app.key('text', 'first words')
        app.key('key', 'enter')
        self.assertEqual((app.editor.text, app.sending), ('first words', []))
        for k in keys:
            app.key('text' if len(k) == 1 else 'key', k)
        app.dispatch = lambda m: None
        app.client.subscribe(app.stream(t), 'orchestration.subscribeThread', {'threadId': tid})
        self.process(app)
        self.assertTrue(app.thread.loaded)
        return app.editor.text, [m['text'] for m in app.sending]

    def test_an_enter_while_the_thread_loads_is_kept(self):
        self.assertEqual(self.early(), ('', ['first words']))
        self.assertEqual(self.early('!'), ('first words!', []))
        self.assertEqual(self.early('esc'), ('first words', []))


class Words(Sample):
    def test_no_ids_in_what_t3_says(self):
        app = self.app()
        name = 'thread:project:0103b393-6992-4fc9-862f-55619829bb50:' \
            'a44bf985-c1e6-4ec7-9220-5593bacb3308'
        app.shell.threads[name] = dict(title='Fix  tabs')
        run = 'run:' + name[-36:]
        for said, want in ((f'Thread {name} is deleted.', 'Thread “Fix tabs” is deleted.'),
                           (f'Run {run} is over', 'Run is over'),
                           (f"No run '{run}'.", 'No run.'), (f'Gone ({run}): x', 'Gone: x'),
                           ('3 files, a-b:c', '3 files, a-b:c')):
            app.say(f'not sent: {said}')
            self.assertEqual(app.notice, 'not sent: ' + want)

    def test_a_held_queue_says_what_sends_it(self):
        app = self.app()
        run = dict(next(iter(app.thread.runs.values())), id='h', status='queued', queueHeld=True,
                   userMessageId='m')
        app.thread.runs = {'h': run}
        self.assertIn('Queue held · alt-q or a new message sends it', '\n'.join(self.plain(app)))
        for w in (10, 20, 40):
            for row in self.plain(app, 20, w):
                self.assertLessEqual(width(row), w)


class Under(Pointer):
    """Subagents: what they do, who asks, and one opened to read"""

    def kid(self, app, name, state='working', up='claude', native=False, asks=None, item=None):
        """As T3 has one: a thread, a row in the shell and one in its parent"""
        up = demo_id(up) if not up.startswith('thread:sub:') else up
        tid, data = f'thread:sub:{name}', app.client.data
        self.count = getattr(self, 'count', 0) + 1
        top = app.shell.top(up)
        old = data.get(tid, {}).get('thread', {})
        thread = dict(id=tid, title=name, projectId='meio', updatedAt=stamp(500 - self.count),
                      createdAt=old.get('createdAt') or stamp(900 - self.count), status='idle',
                      creationSource='provider' if native else 'mcp',
                      activityRunStatus='running' if state == 'working' or asks else None,
                      pendingRuntimeRequest=asks and dict(id='r', kind=asks),
                      lineage=dict(relationshipToParent='subagent', parentThreadId=up,
                                   rootThreadId=top))
        provider = dict(id='p', driver='claudeAgent', nativeThreadRef=dict(nativeId=SID))
        data[tid] = dict(
            thread=thread, messages=[], providerThreads=[] if native else [provider],
            turnItems=[dict(id='q', ordinal=1, type='user_message', text=f'Do {name}',
                            createdBy='agent', status='completed'),
                       dict(id='a', ordinal=2, type='assistant_message', text=f'I am at {name}.',
                            status='completed')] + [dict(
                                id='ask', ordinal=3, type='approval_request', requestId='r',
                                status='waiting', prompt='make the mill')] * bool(asks),
            runs=[] if native else [dict(id='run', ordinal=1, requestedAt=stamp(9),
                                         startedAt=stamp(9), providerThreadId='p',
                                         status='running' if state == 'working' else 'completed')],
            runtimeRequests=[dict(id='r', kind=asks, status='pending', createdAt=stamp(5))]
            * bool(asks))
        items = [i for i in data[up]['turnItems'] if i['id'] != tid]
        data[up]['turnItems'] = items + [dict(
            id=tid, ordinal=100 + len(items), type='subagent', title=name, prompt=f'Do {name}',
            runId='run', childThreadId=tid, startedAt=stamp(75),
            status='running' if state == 'working' else 'completed',
            origin='provider_native' if native else 'app_owned', **item or {})]
        if data[up]['runs']:
            data[up]['providerSessions'] = [dict(id='s', status='ready')]
        app.client.shell_row(tid)
        app.client.publish(up)
        app.client.shell_row(up)
        self.process(app)
        return tid

    def over(self, app, h=35, w=120):
        """What stands between the conversation and the box"""
        rows = self.plain(app, h, w)
        return [r for r in rows[1:app.box_y - 1] if re.match('[◌?] (\\d+ subagents|(?!Agent))', r)]

    def went(self, app):
        self.process(app)
        return app.thread.id

    def test_its_row_says_what_it_does_and_how_it_ended(self):
        app = self.app()
        for state, item, want in (
                ('working', dict(progress='Reading mill.md'), '◌ Agent mill  Reading mill.md 1m15s'),
                ('working', dict(status='pending'), '◌ Agent mill 1m15s'),
                ('done', dict(result='It turns.\nSlowly.', completedAt=stamp(33)),
                 '● Agent mill  It turns. Slowly. 4_s'),
                ('done', dict(status='cancelled', completedAt=stamp(33)), '■ Agent mill  stopped 4_s'),
                ('done', dict(status='failed', result='No water'), '✗ Agent mill')):
            status = item.pop('status', None)
            tid = self.kid(app, 'mill', state, native=True, item=item)
            if status:
                app.client.data[demo_id('claude')]['turnItems'][-1]['status'] = status
                app.client.publish(demo_id('claude'))
                self.process(app)
            shown = [re.sub('4[12]s$', '4_s', r.rstrip()) for r in self.plain(app)]
            self.assertIn(want, shown)
        self.assertIn('  │ No water', shown)
        app.key('key', 'c-o')
        self.assertIn('  │ Do mill', '\n'.join(self.plain(app)))
        self.assertEqual(tid, app.thread.turnItems[tid]['childThreadId'])

    def test_what_one_of_t3s_said_last_stands_for_its_progress(self):
        app = self.app()
        tid = self.kid(app, 'mill')
        for role, want in (('assistant', '◌ Agent mill  The wheel turns 1m15s'),
                           ('user', '◌ Agent mill 1m15s')):
            app.client.data[tid]['thread']['latestVisibleMessage'] = dict(
                role=role, text='The wheel\nturns')
            app.client.shell_row(tid)
            self.process(app)
            self.assertIn(want, [r.rstrip() for r in self.plain(app)])

    def test_it_goes_on_after_its_row_is_done(self):
        app = self.app()
        tid = self.kid(app, 'mill', 'done', item=dict(result='done'))
        self.assertIn('● Agent mill  done', '\n'.join(self.plain(app)))
        app.client.data[tid]['thread'].update(activityRunStatus='running', latestVisibleMessage=dict(
            role='assistant', text='once more'))
        app.client.shell_row(tid)
        self.process(app)
        self.assertIn('◌ Agent mill  once more', '\n'.join(self.plain(app)))

    def test_one_line_over_the_box_while_any_work(self):
        app = self.app()
        for ch in 'half a thought':
            app.key('text', ch)
        self.plain(app)
        box, before = app.box_y, self.over(app)
        self.kid(app, 'mill', native=True, item=dict(progress='Reading a'))
        self.assertEqual(self.over(app), ['◌ mill: Reading a'])
        self.kid(app, 'pond', native=True)
        self.assertEqual(self.over(app), ['◌ 2 subagents · mill: Reading a · pond'])
        self.kid(app, 'fence', asks='command')
        self.assertEqual(self.over(app), ['? 3 subagents · fence asks for permission · '
                                          'mill: Reading a · pond · click it, or ctrl-p'])
        self.assertEqual((before, app.box_y, app.editor.text), ([], box, 'half a thought'))
        for name in ('mill', 'pond', 'fence'):
            self.kid(app, name, 'done')
        self.assertEqual((self.over(app), app.box_y), ([], box))

    def test_the_line_is_one_row_at_any_width(self):
        app = self.app()
        for i in range(10):
            self.kid(app, f'a rather long name, the number {i}', native=i % 2,
                     asks='command' if i == 6 else None, item=dict(progress='Reading ' + 'x' * 90))
        for w in range(24, 200, 7):
            rows = app.subagent_row(w)
            self.assertEqual(len(rows), 1)
            self.assertLessEqual(width(rows[0]), w)
            self.assertRegex(ANSI.sub('', rows[0]), r'a rath(?!.* · .{0,4}$)', w)
            for row in self.plain(app, 30, w):
                self.assertLessEqual(width(row), w)

    def test_a_background_one_is_said_once(self):
        app, jobs = self.app(), []
        tid = self.kid(app, 'mill')
        jobs += [dict(kind='subagent', description='mill', childThreadId=tid),
                 dict(kind='command', description='Build it')]
        app.thread.provider()['pendingBackgroundTasks'] = jobs
        rows = [r.rstrip() for r in self.plain(app)]
        self.assertIn('◌ In the background: Build it', rows)
        self.assertIn('◌ mill', rows)
        # As one ends, T3 has it as a task that names no thread
        self.kid(app, 'fence', native=True, item=dict(nativeItemRef=dict(nativeId='a1')))
        app.thread.provider()['pendingBackgroundTasks'] = [
            dict(kind='background_task', taskId='a1', description='fence')]
        self.assertEqual(app.background_rows(60), [])

    def test_a_native_one_goes_on_after_the_turn(self):
        said = 'Something of it still runs in the background'
        for native, state, run, want in (
                (True, 'working', 'completed', True), (True, 'done', 'completed', False),
                # T3 wakes nobody for a turn that is gone, nor does ours wait for it
                (True, 'working', 'rolled_back', False),
                (False, 'working', 'completed', False)):
            app = self.app()
            app.demo = False
            self.kid(app, 'mill', native=native, state=state)
            t = app.thread
            t.runs['run']['status'] = run
            t.runs['later'] = dict(t.runs['run'], id='later', ordinal=99, status='completed',
                                   userMessageId='m')
            told = native, state, run
            self.assertEqual(t.state(), 'parked' if want else 'idle', told)
            self.assertEqual(t3_rewind.busy(t), said * want, told)
            self.assertEqual(t3_handover.settled(t), not want, told)
            self.assertEqual(t3_spawn.outcome(t, 'm') is None, want, told)

    def test_one_that_nobody_listens_to_any_more(self):
        app = self.app()
        app.demo = False
        mill = self.kid(app, 'mill', native=True)
        self.kid(app, 'wheel', native=True, up=mill)
        t = app.thread
        t.runs['run']['status'] = 'completed'

        def told(what, **payload):
            t.apply(dict(kind='event', sequence=t.sequence + 1, event=dict(
                type=f'provider-session.{what}', payload=payload)))
            return t.state()

        self.assertEqual(t.state(), 'parked')
        self.assertEqual(told('detached', providerSessionId='of another'), 'parked')
        self.assertEqual(told('detached', providerSessionId='s', reason='Archived'), 'idle')
        self.assertEqual(told('attached', id='s', status='ready'), 'parked')
        self.assertEqual(told('updated', id='s', status='ready'), 'parked')
        # A subagent's own thread has none to lose
        t = Thread(mill)
        t.apply(dict(kind='snapshot', snapshotSequence=1, projection=app.client.data[mill]))
        self.assertTrue(t.in_background())

    def woken(self, status='completed'):
        """A turn that started a subagent, and the one that its end woke"""
        app = self.app()
        app.demo = False
        self.kid(app, 'mill', native=True, state='working')
        t = app.thread
        kid = next(i for i in t.turnItems.values() if i['type'] == 'subagent' and
                   i.get('origin') == 'provider_native')
        say = next(i for i in t.turnItems.values() if i['type'] == 'assistant_message')

        def turn(name, ordinal, status, text, source):
            t.runs[name] = dict(t.runs['run'], id=name, ordinal=ordinal, status=status,
                                userMessageId=name)
            t.messages[name] = dict(id=name, creationSource=source, text='')
            t.turnItems[name] = dict(say, id=name, runId=name, ordinal=ordinal * 10**6, text=text)

        turn('m', 98, 'completed', 'I have started it.', 'web')
        return t, kid, lambda: turn('w', 99, status, 'All 12 pass.', 'provider')

    def test_the_starter_hears_the_result(self):
        for status, want in (('completed', 'finished: All 12 pass.'), ('running', None),
                             ('failed', 'stopped on an error: All 12 pass.'),
                             ('rolled_back', 'finished: I have started it.')):
            t, kid, wake = self.woken(status)
            self.assertIsNone(t3_spawn.outcome(t, 'm'))
            kid['status'] = 'completed'
            wake()
            self.assertEqual(t3_spawn.outcome(t, 'm'), want, status)

    def test_the_moment_before_the_turn_it_wakes(self):
        t, kid, wake = self.woken()
        now, seen, told = [100.0], {}, []
        t3 = Mock(shell=Mock(threads={}), thread=lambda tid: t)
        path = Path(tempfile.mkdtemp())/'note.json'
        self.addCleanup(path.parent.rmdir)
        note = dict(message='m', thread=t.id, name='n', parent={}, at=0)
        with patch.object(t3_spawn.time, 'monotonic', lambda: now[0]), \
                patch.object(t3_spawn, 'tell', lambda t3, note, text: told.append(text) or True):
            def look(row):
                t3.shell.threads[t.id] = row
                t3_spawn.step(t3, path, note, seen, {})
            look(1)
            kid['status'] = 'completed'
            look(2)
            now[0] += 1
            wake()
            look(3)
            self.assertEqual(told, [])
            now[0] += t3_spawn.WAKES_IN
            look(3)  # with no news
            self.assertEqual(told, ['finished: All 12 pass.'])

    def test_a_handover_waits_for_the_turn_it_wakes(self):
        t, kid, wake = self.woken()
        entry, now, undone = dict(state='pending', thread=t.id), [100.0], []

        def wait(seconds):
            now[0] += 1
            self.assertLess(now[0], 200, 'never given up')
            if kid['status'] != 'completed':
                kid['status'] = 'completed'
            elif 'w' not in t.runs:
                wake()
                t.runs['w']['status'] = 'running'
            elif now[0] > 110:
                t.runs['w']['status'] = 'completed'

        t3 = Mock(thread=lambda tid: t, news=Mock(wait=wait))
        with patch.object(t3_handover, 'only', lambda *a, **k: contextlib.nullcontext()), \
                patch.object(t3_handover, 'entry_of', lambda token: entry), \
                patch.object(t3_handover, 'asking', lambda: contextlib.nullcontext(t3)), \
                patch.object(t3_handover.time, 'monotonic', lambda: now[0]), \
                patch.object(t3_handover, 'undo', lambda *a: undone.append(now[0]) or True):
            t3_handover.watch('token')
        self.assertEqual(len(undone), 1)
        self.assertGreater(undone[0], 110)

    def test_what_woke_the_agent(self):
        app, note = self.app(), dict(type='notification', summary='Subagent "mill" finished')
        for outcome, mark in (('completed', '●'), ('failed', '✗'), ('cancelled', '■'),
                              ('updated', '●'), (None, '●')):
            rows = draw(dict(note, outcome=outcome), 60, False)
            self.assertEqual([ANSI.sub('', r) for r in rows], [mark + ' Subagent "mill" finished'])
        cut = dict(note, summary='T3 Code restarted', detail='- subagent: mill\n- subagent: barn')
        self.assertEqual([ANSI.sub('', r) for r in draw(cut, 60, False)], ['● T3 Code restarted'])
        self.assertEqual([ANSI.sub('', r) for r in draw(cut, 60, True)], [
            '● T3 Code restarted', '  │ - subagent: mill', '  │ - subagent: barn'])
        self.assertIn('Something in', ANSI.sub('', draw(dict(type='notification'), 60, False)[0]))
        for w in range(8, 60):
            for row in draw(dict(note, summary='x' * 90), w, False):
                self.assertLessEqual(width(row), w)
        # And before the turn it starts
        t = app.thread
        t.messages['q'] = dict(id='q', text='Background task completed.', createdBy='agent',
                               creationSource='provider', notification=note)
        t.runs['q'] = dict(id='q', ordinal=999, status='queued', userMessageId='q')
        for expanded in (False, True):
            app.expanded = expanded
            shown = '\n'.join(self.plain(app))
            self.assertIn('● Subagent "mill" finished', shown)
            self.assertNotIn('Background task completed', shown)
        self.assertEqual([ANSI.sub('', r) for r in app.waiting_rows(60)],
                         ['● Subagent "mill" finished · queued'])

    def test_a_message_to_one_names_it(self):
        app = self.app()
        app.size = (35, 120)
        tid = self.kid(app, 'mill', native=True, state='done',
                       item=dict(nativeItemRef=dict(nativeId='a1')))
        for to, want in (('a1', '→ mill'), ('b2', '→ @b2')):
            app.thread.turnItems['say'] = dict(
                id='say', ordinal=999, runId='run', type='dynamic_tool', toolName='SendMessage',
                status='completed', input=dict(to=to, message='go on'))
            app.thread.timeline, app.cache = None, {}
            rows = [r.rstrip() for r in self.plain(app)]
            self.assertIn(want, rows)
        app.thread.turnItems['say']['input']['to'] = 'a1'
        app.cache = {}
        self.paint(app)
        rows = [r.rstrip() for r in self.plain(app)]
        self.click(app, 4, rows.index('→ mill'))
        self.assertEqual(self.went(app), tid)

    def test_who_of_them_asks_is_in_the_question(self):
        app = self.app('permission')
        item = next(i for i in app.thread.turnItems.values() if i['type'] == 'approval_request')
        for name, want in ((None, ''), ('mill', ' · mill asks'), ('a\x1b[2J\nmill', ' · a mill asks')):
            item['appName'], want = name, 'Permission · Command' + want
            self.assertIn(want, [r.strip() for r in self.plain(app)])
        item['appName'] = 'A long name of one ' * 9
        for w in range(20, 100, 7):
            row = next(r for r in self.plain(app, 35, w) if 'Permission' in r)
            self.assertLessEqual(width(row), w)

    def test_a_click_opens_it_and_selecting_does_not(self):
        app = self.app()
        mill, fence = self.kid(app, 'mill', native=True), self.kid(app, 'fence', asks='command')
        app.size = (35, 120)
        self.paint(app)
        rows = self.plain(app)
        y = next(i for i, r in enumerate(rows) if 'Agent mill' in r)
        for start in (0, 8):
            self.assertEqual(self.mouse(app, ('press', (start, y)), ('drag', (11, y)),
                                        ('release', (11, y))), 'mill')
        self.assertEqual(self.went(app), demo_id('claude'))
        app.key('key', 'esc')
        self.click(app, 9, y)
        self.assertEqual(self.went(app), mill)
        app.key('key', 'c-g')
        self.process(app)
        self.paint(app)
        rows = self.plain(app)
        y = next(i for i, r in enumerate(rows) if r.startswith('? 2 subagents'))
        self.click(app, rows[y].index('fence'), y)
        self.assertEqual(self.went(app), fence)

    def test_back_in_its_parent_where_he_was(self):
        app = self.app('codex')
        app.open(demo_id('claude'))
        self.process(app)
        data = app.client.data[demo_id('claude')]['turnItems']
        data += [dict(id=f'n{i}', ordinal=20 + i, type='assistant_message', text=f'word {i}',
                      status='completed') for i in range(60)]
        mill = self.kid(app, 'mill')
        app.key('text', 'a thought')
        app.key('key', 'left')
        self.plain(app)
        app.key('wheel', -8)
        before = self.plain(app)
        app.open(mill)
        self.process(app)
        self.assertIn('I am at mill.', '\n'.join(self.plain(app)))
        app.key('key', 'c-g')
        self.assertEqual(self.went(app), demo_id('claude'))
        self.assertEqual(self.plain(app), before)
        self.assertEqual((app.editor.text, app.editor.at), ('a thought', 8))
        app.key('key', 'c-g')
        self.assertEqual(self.went(app), demo_id('codex'), 'and not into the subagent again')

    def names(self, app):
        return [t['title'] if t else None for t in app.picks()]

    def test_ctrl_p_has_them_below_their_thread(self):
        app = self.app()
        self.assertEqual(self.names(app), [None, *(first := [
            'Gear search', 'Review the ring change', 'Run the test suite', 'Gear search'])])
        for i in range(7):
            self.kid(app, f'old {i}', 'done')
        self.kid(app, 'other', up='permission')
        self.kid(app, 'mill')
        deep = self.kid(app, 'deep', up='thread:sub:mill', native=True)
        self.kid(app, 'fence', asks='command')
        names = self.names(app)
        at = names.index('fence')
        self.assertEqual(names[at:at + 8], ['fence', 'mill', 'deep', *(f'old {i}' for i in (6, 5, 4, 3, 2))])
        self.assertEqual(app.picks()[at - 1]['id'], demo_id('claude'))
        self.assertEqual([n for n in names if n in first], first)
        self.assertFalse({'other', 'old 1'} & set(names))
        app.key('key', 'c-p')
        shown = '\n'.join(self.plain(app))
        self.assertRegex(shown, r'\? └ fence .* asking')
        self.assertRegex(shown, r'◉ └ mill .* working')
        app.key('text', 'old')
        self.assertEqual(self.names(app), [f'old {i}' for i in range(6, -1, -1)])
        app.key('key', 'enter')
        self.process(app)
        # From one of them the others are there too
        app.key('key', 'c-p')
        self.assertEqual(self.names(app)[at:at + 3], ['fence', 'mill', 'deep'])
        app.open(deep)
        self.assertRegex(ANSI.sub('', '\n'.join(app.rail(35, 60))), r'▎ . Gear search')
        app.key('key', 'c-g')
        self.assertEqual(self.went(app), 'thread:sub:mill')

    def test_its_parent_counts_as_asking(self):
        app = self.app()
        self.kid(app, 'mill', native=True)
        app.key('key', 'c-p')
        self.assertRegex('\n'.join(self.plain(app)), r'◌ Gear search .* parked')
        self.kid(app, 'fence', asks='command', up='thread:sub:mill')
        shown = '\n'.join(self.plain(app))
        self.assertRegex(shown, r'\? Gear search .* asking')
        self.assertRegex(shown, r'\? └ mill .* asking')
        app.key('text', 'asking gear')
        self.assertEqual(app.picks()[0]['id'], demo_id('claude'))
        app.key('key', 'esc')
        self.assertIn('● asking', self.plain(app)[0])
        app.open(demo_id('codex'))
        self.process(app)
        self.assertRegex('\n'.join(ANSI.sub('', r) for r in app.rail(35, 60)), r'\? Gear search')

    def test_who_waits_for_the_user(self):
        app = self.app()
        for asks, more, want in (
                ('command', {}, True), ('mcp-elicitation', {}, True),
                ('auth_refresh', {}, False), ('user_input', {}, False),
                ('command', dict(activityRunStatus=None), False),
                ('command', dict(creationSource='provider'), False),
                ('command', dict(deletedAt=stamp()), False)):
            row = app.client.data[self.kid(app, 'mill', asks=asks)]['thread']
            row.update(more)
            app.client.shell_row('thread:sub:mill')
            self.process(app)
            self.assertEqual(demo_id('claude') in app.shell.askers(), want, (asks, more))
            self.assertEqual(any('?' in r for r in self.over(app)), want, (asks, more))
            if asks == 'user_input':
                self.assertEqual(self.over(app), ['◌ mill: asks its parent'])
        row.update(deletedAt=None, activityRunStatus='running', creationSource='mcp',
                   pendingRuntimeRequest=dict(kind='user_input', userOnly=True))
        app.client.shell_row('thread:sub:mill')
        self.process(app)
        self.assertEqual(self.over(app), ['? mill asks you · click it, or ctrl-p'])

    def test_what_one_asks_is_answered_there_only(self):
        app = self.app()
        fence = self.kid(app, 'fence', asks='command')
        now = time.monotonic()
        for wait in (0, 2):
            app.attend(now + wait)
        self.assertIsNone(app.focus, 'never the keyboard in its parent')
        app.key('text', '1')
        self.assertEqual(app.editor.text, '1')
        app.key('key', 'backspace')
        app.open(fence)
        self.process(app)
        for wait in (0, 2):
            app.attend(now + wait)
        shown = '\n'.join(self.plain(app))
        self.assertIn('make the mill', shown)
        self.assertIn('ctrl-g back', shown)
        self.assertNotIn('esc to stop', shown)
        app.client.command = Mock()
        while not app.jobs.empty():
            app.jobs.get()
        for _ in range(2):
            app.key('key', 'esc')
        self.assertTrue(app.focus and app.jobs.empty(), 'and nothing is stopped')
        app.guard = lambda *a: lambda: None
        while not app.jobs.empty():
            app.jobs.get()
        self.paint(app)
        app.key('text', '1')
        app.jobs.get_nowait()[0]()
        self.assertEqual(app.client.command.call_args.kwargs, dict(
            threadId=fence, requestId='r', decision='accept'))

    def test_nothing_is_sent_or_changed_from_one(self):
        app = self.app()
        for native in (True, False):
            tid = self.kid(app, f'mill {native}', native=native)
            app.open(tid)
            self.process(app)
            self.assertIn('Only to read', '\n'.join(self.plain(app)))
            while not app.jobs.empty():
                app.jobs.get()
            app.client.command = Mock()
            app.key('text', '@gear do more')
            for key in ('enter', 'c-enter', 's-tab', *['tab'] * (not native)):
                app.key('key', key)
                self.assertIn('Only to read: @gear-search gives it its work',
                              self.plain(app)[-1], key)
                app.notice = ''
            self.assertEqual(app.editor.text, '@gear do more')
            for text in ('/rename x', '/model', '/mode plan', '/mail a b'):
                app.editor.set(text)
                app.key('key', 'enter')
                self.assertEqual((app.editor.text, app.panel), (text, None))
            self.assertTrue(app.jobs.empty())
            app.client.command.assert_not_called()
            app.editor.set('/id')
            app.key('key', 'enter')
            self.assertIsNotNone(app.identity)
            app.key('key', 'esc')

    def test_one_of_codex_is_not_offered_to_be_stopped(self):
        for native in (True, False):
            app = self.app()
            tid = self.kid(app, 'mill', native=native)
            app.client.data[tid]['providerThreads'] = [
                dict(id='p', driver='codex', nativeThreadRef=dict(nativeId=SID))]
            app.client.data[tid]['thread']['activeProviderThreadId'] = 'p'
            app.open(tid)
            self.process(app)
            app.apart = Mock()
            self.assertEqual('esc twice' in app.footer(120), not native)
            for _ in range(2):
                app.key('key', 'esc')
                self.assertEqual("T3 cannot stop one of Codex's own · esc in @gear-search stops it "
                                 'with its turn' in app.footer(120), native)
                later(app)
            self.assertEqual(app.apart.called, not native)

    def test_esc_twice_stops_that_one_alone(self):
        for native in (True, False):
            app = self.app()
            tid = self.kid(app, 'mill', native=native)
            app.open(tid)
            self.process(app)
            jobs = []
            app.apart = lambda run, done: jobs.append((run, done))
            # A long parent has no row of it any more
            app.client.projection = lambda of: dict(projection=dict(
                turnItems=[dict(childThreadId=tid, subagentId='node', runId='run',
                                status='cancelled')] if native else [],
                runs=[dict(id='run', status='interrupted')] if of == tid else []))
            app.client.command = Mock()
            self.assertIn('esc twice stops it', app.footer(120))
            app.key('key', 'esc')
            self.assertIn('esc again stops this subagent · @gear-search goes on', app.footer(120))
            app.key('key', 'esc')
            app.touched -= 1
            app.key('key', 'esc')
            self.assertEqual(jobs, [], 'a key held down is no second press')
            later(app)
            app.key('key', 'esc')
            later(app)
            app.key('key', 'esc')
            (run, done), = jobs
            done(run())
            self.assertEqual(app.client.command.call_args.args,
                             ('subagent.stop' if native else 'run.interrupt',))
            self.assertEqual(app.client.command.call_args.kwargs, dict(
                threadId=demo_id('claude'), runId='run', subagentId='node') if native else dict(
                threadId=tid, runId='run', reason='Stopped by the user in the terminal'))
            self.assertIn('Stopped · @gear-search is told', app.footer(120))
            done(False)
            self.assertIn('it still works', app.footer(120))
            done(t3_client.T3Error('no'))
            self.assertIn('Not stopped: no', app.footer(120))

    def test_esc_in_one_that_is_done_stops_nothing(self):
        app = self.app()
        app.open(self.kid(app, 'mill', state='done'))
        self.process(app)
        for _ in range(3):
            later(app)
            app.key('key', 'esc')
            self.assertIn('Only to read', app.footer(120))
        self.assertNotIn('esc twice', app.footnote(120).replace(app.notice, ''))

    def test_what_waits_in_its_queue_is_not_taken_back(self):
        app = self.app()
        tid = self.kid(app, 'mill')
        p = app.client.data[tid]
        p['runs'].append(dict(id='q', ordinal=2, status='queued', userMessageId='m', queueHeld=True))
        p['messages'].append(dict(id='m', text='more', createdBy='user'))
        app.open(tid)
        self.process(app)
        while not app.jobs.empty():
            app.jobs.get()
        for key in ('up', 'm-q'):
            app.key('key', key)
        self.assertTrue(app.jobs.empty())

    def test_none_is_subscribed_to_before_it_is_opened(self):
        app = self.app()
        app.client.subscribe = Mock(side_effect=app.client.subscribe)
        app.client.unsubscribe = Mock()
        kids = [self.kid(app, f'mill {i}', asks='command' if i == 4 else None) for i in range(10)]
        self.plain(app)
        app.key('key', 'c-p')
        self.plain(app)
        app.client.subscribe.assert_not_called()
        app.open(kids[4])
        app.key('key', 'c-g')
        # No next message is suggested where none can be sent
        self.assertEqual([c.args[0] for c in app.client.subscribe.call_args_list],
                         ['thread ' + kids[4], *(x + demo_id('claude') for x in ('thread ', 'guess '))])
        self.assertEqual([c.args[0] for c in app.client.unsubscribe.call_args_list],
                         [x + tid for tid in (demo_id('claude'), kids[4])
                          for x in ('thread ', 'guess ')])

    def test_an_open_one_says_who_else_waits_for_an_answer(self):
        app = self.app()
        mill = self.kid(app, 'mill', native=True)
        self.kid(app, 'pond')
        app.open(mill)
        self.process(app)
        self.assertIn('● working', self.plain(app)[0], 'though it has no turns')
        self.assertIn('mill · subagent of @gear-search', self.plain(app)[0])
        self.assertEqual(self.over(app), [])
        app.client.data[demo_id('claude')]['thread']['pendingRuntimeRequest'] = True
        app.client.shell_row(demo_id('claude'))
        self.kid(app, 'fence', asks='command')
        line, = self.over(app)
        self.assertEqual(line, '? Gear search asks · fence asks for permission · click it, or ctrl-p')
        # Its parent has left the list, and can be read all the same
        del app.shell.threads[demo_id('claude')]
        app.key('key', 'c-g')
        self.assertEqual(app.thread.id, demo_id('claude'))

    def test_the_pane_stays_its_parents(self):
        app = self.app()
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(t3_link, 'THREADS', Path(tmp)):
            up = threading.Event()
            up.set()
            pane = t3_link.Pane(Mock(base='', link_up=up), app.shell, pane='')
            pane.writer = True
            mill = self.kid(app, 'mill', native=True)
            pane.show(app.thread)
            had = dict(pane.wanted)
            self.assertIsNone(app.its_top())
            app.open(mill)
            self.process(app)
            top = app.its_top()
            self.assertEqual(top['id'], demo_id('claude'))
            # What T3 has of a native one is the same state from either side
            jobs = [dict(taskId='a1', kind='subagent', childThreadId=app.thread.id)]
            pane.show(app.thread, dict(top, pendingBackgroundTasks=jobs))
            self.assertEqual(pane.wanted, had)
            self.assertEqual(had['state'], 'shell')
            for more, state in (({}, 'idle'), (dict(activityRunStatus='running'), 'busy'),
                                (dict(activityRunStatus=None, pendingBackgroundTasks=[
                                    dict(taskId='x')]), 'shell'),
                                (dict(pendingBackgroundTasks=[
                                    dict(taskId='node:delegated-task:x')]), 'idle')):
                pane.show(app.thread, dict(top, **more))
                self.assertEqual(pane.wanted, dict(had, state=state))
            # A window started on it knows its parent from an earlier one
            (Path(tmp)/'x.json').write_text(json.dumps(dict(
                thread=top['id'], sid=SID, driver='claudeAgent', name='x', cwd='/there')))
            pane.wanted = None
            pane.show(app.thread, top)
            self.assertEqual([pane.wanted[k] for k in ('thread', 'sid', 'name', 'cwd')],
                             [top['id'], SID, 'Gear search', '/there'])

    def test_so_does_the_name_of_its_tab(self):
        app = self.app('codex')
        app.demo = False
        app.open(self.kid(app, 'mill', up='codex'))
        self.process(app)
        self.paint(app)
        self.assertIn(b'\x1b]2;Review the ring change\x1b', b''.join(self.sent))

    def test_typed_before_one_that_is_not_listed_is_here_stays_in_the_box(self):
        app = self.app()
        app.guard = lambda *a: lambda: None
        tid = self.kid(app, 'mill')
        app.shell.threads.pop(tid)
        app.open(tid)
        app.key('text', 'do more')
        app.key('key', 'enter')
        app.client.command = Mock()
        self.process(app)
        while not app.jobs.empty():
            app.jobs.get()[0]()
        app.client.command.assert_not_called()
        self.assertEqual(app.editor.text, 'do more')

    def test_a_question_for_its_parent_does_not_take_the_keyboard(self):
        app = self.app()
        tid = self.kid(app, 'mill', asks='user_input')
        app.client.data[tid]['turnItems'][-1].update(type='user_input_request', questions=[dict(
            id='q', header='Mill', question='Which?', options=[dict(label='A', description='')])])
        app.open(tid)
        self.process(app)
        now, app.reply = time.monotonic(), Mock()
        for wait in (0, 2):
            app.attend(now + wait)
        app.key('key', 'enter')
        app.reply.assert_not_called()
        app.key('key', 'tab')
        self.paint(app)
        app.key('key', 'enter')
        app.reply.assert_called_once_with(answers={'q': 'A'})

    def test_the_pane_never_goes_to_one_whose_parent_left_the_list(self):
        app = self.app()
        app.pane_link = Mock()
        app.show_pane()
        app.pane_link.show.assert_called_once_with(app.thread, None)
        app.open(self.kid(app, 'mill'))
        self.process(app)
        del app.shell.threads[demo_id('claude')]
        app.show_pane()
        app.pane_link.show.assert_called_once()

    def test_one_whose_session_died_as_it_asked_is_not_at_work(self):
        app = self.app()
        tid = self.kid(app, 'mill', asks='command')
        app.client.data[tid]['thread']['activityRunStatus'] = None
        app.client.shell_row(tid)
        self.process(app)
        self.assertEqual(self.over(app), [])

    def test_the_last_thread_is_never_one(self):
        app = self.app()
        with tempfile.TemporaryDirectory() as tmp:
            app.remember = Path(tmp)/'last'
            for tid in (demo_id('codex'), self.kid(app, 'mill')):
                app.open(tid)
                self.process(app)
            self.assertEqual(app.remember.read_text(), demo_id('codex'))


class Early(Sample):
    """Keys from before T3 said which threads there are"""
    def before(self, want):
        from t3_demo import Demo
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = t3_ui.App(Demo(), want, mail=True)
        app.cache_root, app.demo, app.link, app.size = tmp.name, True, True, (35, 120)
        self.addCleanup(os.close, app.wake_r)
        self.addCleanup(app.leave)
        return app

    def found(self, app):
        app.client.subscribe('shell', '', {})
        self.process(app)

    def test_ctrl_d_does_not_leave_with_words_typed(self):
        app = self.before(demo_id('claude'))
        app.key('text', 'some words')
        app.key('key', 'c-d')
        self.assertTrue(app.running)
        self.found(app)
        self.assertEqual(app.editor.text, 'some words')
        app = self.before(demo_id('claude'))
        app.key('key', 'c-d')
        self.assertFalse(app.running)

    def test_ctrl_c_clears_as_it_does_later_and_leaves(self):
        app = self.before(demo_id('claude'))
        app.key('text', 'some words')
        app.key('key', 'c-c')
        app.key('text', 'others')
        self.found(app)
        self.assertEqual(app.editor.text, 'others')
        self.assertIn('some words', app.earlier())
        app = self.before(demo_id('claude'))
        app.key('text', 'some words')
        for _ in range(3):
            app.key('key', 'c-c')
        self.assertFalse(app.running)

    def test_words_for_a_list_filter_it_and_open_nothing(self):
        app = self.before('no such thread')
        app.key('text', 'gear')
        app.key('paste', ' se\narch')
        app.key('key', 'enter')
        app.key('text', 'more')
        self.found(app)
        self.assertIsNone(app.thread)
        self.assertEqual(app.filter.text, 'gear se arch')


class Resize(Sample):
    def test_a_queued_message_read_in_full_keeps_its_place_when_it_starts(self):
        for ends in ('starts', 'starts, and its item comes later', 'is taken back'):
            app = self.app()
            t = app.thread
            text = '[from ann] ' + '\n'.join(f'line {i}' for i in range(80))
            t.messages['q'] = dict(id='q', text=text, createdBy='agent')
            t.runs['q'] = dict(id='q', ordinal=999, status='queued', userMessageId='q',
                               requestedAt='2026-12-24T03:00:00Z')
            t.timeline, app.expanded, app.cache = None, True, {}
            app.frame(20, 80)
            app.key('wheel', -5)
            app.frame(20, 80)
            place = app.top
            self.assertEqual(place[0], 'queued:q')
            if ends == 'is taken back':
                del t.runs['q']
            else:
                t.runs['q']['status'] = 'running'
            if ends == 'starts':
                t.turnItems['qi'] = dict(id='qi', ordinal=99999, runId='q', type='user_message',
                                         text=text, createdBy='agent')
            t.timeline = None
            items = app.chat_items()
            app.frame(20, 80)
            i, off = app.locate(items)
            self.assertEqual(i, len(items) - 1, ends)
            self.assertEqual(off, place[1] if ends == 'starts' else off, ends)

    def reply(self, text):
        app = self.app()
        app.thread.turnItems = {n: dict(id=n, type='assistant_message', text=body, ordinal=i,
                                        status='completed')
                                for i, (n, body) in enumerate((('a', text), ('b', text)))}
        app.thread.timeline = None
        return app

    def top(self, app, w):
        return self.plain(app, 20, w)[1].split()

    def test_the_same_words_stay_at_the_top(self):
        words = [f'w{i}' for i in range(900)]
        app = self.reply('\n\n'.join(' '.join(words[i:i + 90]) for i in range(0, 900, 90)))
        self.plain(app, 20, 100)
        app.scroll(-44)
        first = self.top(app, 100)
        at = first[0]
        for w in (60, 40, 75, 140, 33, 100):
            self.assertIn(at, self.top(app, w), w)
        for w in range(99, 40, -1):
            self.top(app, w)
        for w in range(41, 101):
            self.top(app, w)
        self.assertEqual(self.top(app, 100), first)

    def test_the_same_words_stay_under_a_table(self):
        table = '\n'.join(['| Check | State | Notes |', '|---|:-:|---|'] + [
            f'| `t{i}` | pass | {"a note with \\\\| and more words " * 3}|' for i in range(12)])
        app = self.reply(f'{table}\n\n' + ' '.join(f'w{i}' for i in range(400)) + f'\n\n{table}')
        self.plain(app, 20, 100)
        for back in range(20, 70, 9):
            app.follow = True
            self.plain(app, 20, 100)
            app.scroll(-back)
            first = self.top(app, 100)
            at = next((word for word in first if re.fullmatch(r'[tw]\d+', word)), None)
            for w in (60, 44, 75, 140, 33, 100):
                shown = self.top(app, w)
                if at:
                    self.assertIn(at, shown, (back, w))
            # A border holds no text to come back to
            self.assertEqual(first, shown if at else first, back)

    def test_scrolling_after_it_starts_from_there(self):
        app = self.reply(' '.join(f'w{i}' for i in range(900)))
        self.plain(app, 20, 100)
        app.scroll(-30)
        self.top(app, 100)
        app.size = (20, 50)
        app.scroll(-1)
        above = self.top(app, 50)
        app.scroll(1)
        self.assertEqual(int(self.top(app, 50)[0][1:]), int(above[-1][1:]) + 1)

    def test_a_larger_window_near_the_end_and_back(self):
        for h, w in ((20, 200), (45, 100), (60, 220)):
            app = self.reply(' '.join(f'w{i}' for i in range(900)))
            self.plain(app, 20, 100)
            app.scroll(-10)
            first = self.top(app, 100)
            rows = '\n'.join(self.plain(app, h, w))
            self.assertIn('w899', rows)
            self.assertNotIn('scrolled back', rows)
            self.assertEqual(self.top(app, 100), first)
            self.assertFalse(app.follow)

    def test_scrolling_in_the_larger_one_starts_from_what_it_shows(self):
        app = self.reply(' '.join(f'w{i}' for i in range(900)))
        self.plain(app, 20, 100)
        app.scroll(-10)
        self.top(app, 100)
        shown = self.plain(app, 40, 100)
        app.scroll(-3)
        self.assertEqual(self.plain(app, 40, 100)[4:8], shown[1:5])
        app.scroll(-3)
        self.plain(app, 60, 100)
        app.scroll(3)
        self.plain(app, 60, 100)
        self.assertTrue(app.follow)

    def test_what_comes_in_a_larger_one_moves_the_place_no_further_than_the_top(self):
        app = self.reply(' '.join(f'w{i}' for i in range(900)))
        self.plain(app, 20, 100)
        app.scroll(-10)
        first = self.top(app, 100)
        self.plain(app, 40, 100)
        for n in range(5):
            app.thread.turnItems[f'n{n}'] = dict(
                id=f'n{n}', type='assistant_message', ordinal=9 + n, status='completed',
                text='\n\n'.join(f'new{n} {m}' for m in range(6)))
            app.thread.timeline = None
            rows = self.plain(app, 40, 100)
        self.assertEqual(rows[1].split(), first)

    def test_rows_cut_to_the_width(self):
        words = lambda k: ' '.join(f'{k}x{i}' for i in range(25))
        for fields in (dict(type='file_change', fileName='f.py',
                            diffStr='\n'.join('+' + words(f'd{j}') for j in range(60))),
                       dict(type='command_execution', input=words('in'),
                            output='\n'.join(words(f'd{j}') for j in range(60)))):
            app = self.app()
            app.expanded = True
            app.thread.turnItems = {str(n): dict(fields, id=str(n), ordinal=n, status='completed')
                                    for n in range(3)}
            app.thread.timeline = None
            self.plain(app, 20, 100)
            app.scroll(-60)
            first = re.search(r'd\d+x', self.plain(app, 20, 100)[1])[0]
            for w in (60, 140, 45, 100, 180):
                self.assertIn(first, self.plain(app, 20, w)[1], w)

    def test_each_thread_has_its_own_width(self):
        app = self.reply(' '.join(f'w{i}' for i in range(900)))
        self.plain(app, 20, 100)
        app.scroll(-30)
        at, tid = self.top(app, 100)[0], app.thread.id
        items = app.thread.turnItems
        app.open(demo_id('codex'))
        self.process(app)
        self.plain(app, 20, 50)
        app.open(tid)
        self.process(app)
        app.thread.turnItems, app.thread.timeline = items, None
        self.assertIn(at, self.top(app, 50))


class DemoMail(Sample):
    def settle(self, app):
        app.next_mail = 0
        app.poll_mail(time.monotonic())
        while not app.mail_jobs.empty():
            run, done = app.mail_jobs.get()
            done(run())

    def test_three_states_and_a_mac(self):
        app = self.app()
        app.key('key', 'c-n')
        self.settle(app)
        text = '\n'.join(self.plain(app))
        for state in ('waiting for mac', 'on mac, unread', 'read'):
            self.assertRegex(text, f'To ring-review@mac  claude:[0-9a-f]{{6}}  {state}\n')
        self.assertIn('DEMO', text)
        self.assertNotIn('retry', text)
        app.key('key', 'esc')
        app.key('text', '@mac')
        self.settle(app)
        self.assertRegex('\n'.join(self.plain(app)), 'ring-review@mac .* list 5m old')
        app.key('key', 'enter')
        app.key('text', 'over to you')
        app.key('key', 'enter')
        self.settle(app)
        self.assertIn('To ring-review@mac · waiting for mac', app.footer(120))
        app.client.mail[-1]['at'] -= 9
        self.settle(app)
        app.notice = ''
        self.assertIn('To ring-review@mac · on mac, unread', app.footer(120))

    def test_a_name_that_is_not_there(self):
        for name in ('nobody', 'x@mac', 't3:gear-search'):
            app = self.app()
            app.editor.set(f'/mail {name} hi')
            app.submit()
            run, done = app.mail_jobs.get()
            try:
                run()
            except Exception as error:
                done(error)
            self.assertEqual(app.editor.text, f'/mail {name} hi')
            self.assertIsNone(app.recipient)


class MessageIds(Sample):
    """agent_mail's own store in a temporary home, and no T3: the recipients are far"""

    def setUp(self):
        from unittest.mock import patch
        import agent_mail
        self.mail = agent_mail
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.dict(os.environ, CC_MAIL_HOME=tmp.name, CC_MAIL_HOST='pc')
        p.start()
        self.addCleanup(p.stop)
        agent_mail.save_peer('mac', [dict(kind='claude', id=Mail.A, name=n, state='idle', where='w')
                                     if n == 'alpha' else
                                     dict(kind='claude', id=Mail.B, name=n, state='idle', where='w')
                                     for n in ('alpha', 'beta')])
        self.ui = self.app()
        self.ui.demo = False

    def pick(self, name):
        self.ui.key('text', '@' + name)
        self.ui.mail_jobs.get()[1]([r for r in self.mail.recipients() if r['host'] == 'mac'])
        self.ui.key('key', 'enter')

    def enter(self, lost=False):
        """lost: it was stored and the UI was not told"""
        self.ui.key('key', 'enter')
        run, done = self.ui.mail_jobs.get()
        try:
            result = run()
        except Exception as error:
            result = error
        done(OSError('no answer') if lost else result)

    def stored(self):
        return [(m['text'], m['to']['name']) for m in self.mail.messages()]

    def test_the_same_words_again_are_the_same_message(self):
        self.pick('alpha')
        self.ui.key('text', 'one')
        self.enter(lost=True)
        self.assertEqual(self.ui.editor.text, 'one')
        self.enter()
        self.assertEqual(self.stored(), [('one', 'alpha')])
        self.assertIsNone(self.ui.recipient)

    def test_an_edit_after_an_unknown_delivery_asks_first(self):
        self.pick('alpha')
        self.ui.key('text', 'one')
        self.enter(lost=True)
        self.ui.key('text', ' two')
        self.enter()
        self.assertEqual(self.stored(), [('one', 'alpha')])
        self.assertEqual(self.ui.editor.text, 'one two')
        self.assertIn('first version was sent', self.ui.footer(100))
        self.enter()
        self.assertEqual(self.stored(), [('one', 'alpha'), ('one two', 'alpha')])
        self.assertEqual(self.ui.editor.text, '')
        self.assertNotIn('first version', self.ui.footer(100))

    def test_an_edit_of_what_was_never_stored_just_goes(self):
        from unittest.mock import patch
        self.pick('alpha')
        before = self.ui.recipient['mid']
        self.ui.key('text', 'one')
        with patch.object(self.mail, 'send', side_effect=OSError('disk')):
            self.enter()
        self.ui.key('text', ' two')
        self.enter()
        m, = self.mail.messages()
        self.assertEqual(m['text'], 'one two')
        self.assertNotEqual(m['id'], before)

    def test_another_recipient_is_another_message(self):
        self.pick('alpha')
        self.ui.key('text', 'one')
        self.enter(lost=True)
        self.ui.key('key', 'esc')
        self.ui.key('key', 'c-c')
        self.pick('beta')
        self.ui.key('text', 'one')
        self.enter()
        self.assertEqual(self.stored(), [('one', 'alpha'), ('one', 'beta')])

    def test_the_edit_is_still_asked_about_after_a_kill(self):
        self.pick('alpha')
        self.ui.key('text', 'one')
        self.enter(lost=True)
        self.ui.save()
        for text in ('one', 'one two'):
            again = t3_ui.App(self.ui.client, mail=True)
            again.cache_root, again.link = self.ui.cache_root, True
            self.addCleanup(os.close, again.wake_r)
            self.addCleanup(again.leave)
            self.ui.leave()
            again.client.subscribe('shell', '', {})
            self.process(again)
            again.open(demo_id('claude'))
            self.process(again)
            self.ui = again
            self.assertEqual(again.editor.text, text)
            if text == 'one':
                again.key('text', ' two')
                self.enter()
            self.assertIn('first version was sent', again.footer(100))
            self.assertEqual(len(self.stored()), 1)
        self.enter()
        self.assertEqual(self.stored()[1:], [('one two', 'alpha')])

    def test_a_draft_saved_by_the_last_version(self):
        """It has an id and no record of the words first sent under it"""
        self.pick('alpha')
        self.ui.key('text', 'one')
        self.enter(lost=True)
        del self.ui.recipient['sent']
        self.ui.key('text', ' two')
        self.enter()
        self.assertIn('first version was sent', self.ui.footer(100))
        self.enter()
        self.assertEqual(len(self.stored()), 2)


class Workspace(Sample):
    def test_draft_writer(self):
        with tempfile.TemporaryDirectory() as d:
            drafts = t3_ui.Drafts('test', 'a', d)
            entered, release = threading.Event(), threading.Event()
            original = drafts.write
            def write(record):
                if record['draft'] == 'old':
                    entered.set()
                    release.wait(2)
                original(record)
            drafts.write = write
            drafts.save(dict(draft='old'), background=True)
            self.assertTrue(entered.wait(2))
            drafts.save(dict(draft='stale'), background=True)
            later = threading.Thread(target=drafts.save, args=(dict(draft='latest'),))
            later.start()
            release.set()
            later.join(2)
            drafts.close()
            self.assertEqual(json.loads(drafts.path.read_text())['draft'], 'latest')

    def two(self, first, second, **kept):
        """The second window on a thread, once the first, with those words in it, has ended"""
        one, two = self.app(), self.app()
        for app in (one, two):
            app.cache_root = one.cache_root
            app.open(demo_id('codex'))
            self.process(app)
        self.assertEqual((one.drafts.mine, two.drafts.mine), (True, False))
        one.editor.set(first)
        two.editor.set(second)
        for name, value in kept.items():
            setattr(one, name, value)
        with patch.object(t3_ui.Drafts, 'FREE', 0.05):
            two.take_drafts()
            self.assertFalse(two.drafts.mine)
            record = one.record()
            one.leave()
            self.assertEqual(json.loads(two.drafts.path.read_text()), record)
            two.take_drafts()
            self.assertFalse(two.drafts.mine)  # it may only be starting again
            time.sleep(0.06)
            two.take_drafts()
        self.assertTrue(two.drafts.mine)
        self.process(two)
        return two

    def test_the_second_window_keeps_the_draft_once_the_first_has_ended(self):
        two = self.two('old words', '')
        self.assertEqual(two.editor.text, 'old words')
        two.key('text', '!')
        path = two.drafts.path
        two.leave()
        self.assertEqual(json.loads(path.read_text())['draft'], 'old words!')

    def test_words_in_both_windows_are_both_kept(self):
        two = self.two('old words', 'new words', stash='aside', cleared=[[0, 'older']])
        self.assertEqual((two.editor.text, two.stash), ('new words', 'aside'))
        saved = json.loads(two.drafts.path.read_text())
        self.assertEqual(saved['draft'], 'new words')
        self.assertEqual([text for _, text in saved['cleared']], ['older', 'old words'])
        two.key('key', 'up')
        self.assertEqual(two.editor.text, 'old words')

    def test_what_the_first_was_sending_is_looked_up(self):
        two = self.two('', 'new', lost=[dict(cid='c', mid='never-there', text='on its way')])
        self.assertEqual((two.editor.text, two.lost), ('on its way\n\nnew', []))

    def test_a_window_that_restarts_itself_keeps_its_draft(self):
        with tempfile.TemporaryDirectory() as d:
            one, two = (t3_ui.Drafts('test', 'a', d) for _ in range(2))
            one.close()
            self.assertFalse(two.take())
            again = t3_ui.Drafts('test', 'a', d)
            self.assertTrue(again.mine)
            self.assertFalse(two.take())
            self.assertIsNone(two.free_since)
            for x in (again, two):
                x.close()

    def test_a_slow_restart_never_lets_go_of_its_draft(self):
        again = '''import os, sys, time
sys.path.insert(0, os.environ['FLEET'])
import t3_ui, t3_update
from types import SimpleNamespace as Some
if os.environ.pop(t3_update.SAID, ''):
    assert os.environ.pop(t3_update.BEFORE) == 'b'
    print('starting', flush=True)
    time.sleep(0.5)
    other = t3_ui.Drafts('test', 'b', os.environ['CACHE'])
    drafts = t3_ui.Drafts('test', 'a', os.environ['CACHE'])
    print(drafts.mine, os.get_inheritable(drafts.lock.fileno()), flush=True)
    sys.stdin.read()
else:
    drafts = t3_ui.Drafts('test', 'a', os.environ['CACHE'])
    print(drafts.mine, flush=True)
    sys.stdin.readline()
    t3_update.Update.replace(Some(
        thread=Some(id='a'), remember='', previous='b', drafts=drafts))
'''
        with tempfile.TemporaryDirectory() as d, patch.object(t3_ui.Drafts, 'FREE', 0):
            script = Path(d)/'again.py'
            script.write_text(again)
            env = dict(os.environ, CACHE=d, FLEET=str(Path(t3_ui.__file__).parent))
            with subprocess.Popen([sys.executable, '-B', script], env=env, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
                self.assertEqual(p.stdout.readline(), 'True\n')
                two = t3_ui.Drafts('test', 'a', d)
                p.stdin.write('\n')
                p.stdin.flush()
                taken, said = [], []
                reader = threading.Thread(target=lambda: said.extend(p.stdout.readline()
                                                                     for _ in range(2)))
                reader.start()
                while reader.is_alive():
                    taken.append(two.take())
                    time.sleep(0.002)
                self.assertEqual(said, ['starting\n', 'True False\n'])
                self.assertFalse(any(taken))
                p.stdin.close()
                p.wait(5)
            self.assertTrue(two.take())
            two.close()

    def test_select_before_answer(self):
        app = self.app('permission')
        count = app.jobs.qsize()
        app.key('key', 'tab')
        app.key('key', 'up')
        self.assertEqual(app.focus['at'], 2)
        self.assertEqual(app.jobs.qsize(), count)
        app.key('key', 'enter')
        self.assertEqual(app.jobs.qsize(), count + 1)

    def test_literal_fence(self):
        rows = markdown('```sh\n```python\n**literal**\n```', 60)
        self.assertIn('**literal**', '\n'.join(rows))

    def test_flip_before_load(self):
        app = self.app()
        app.screen = app.frame(35, 120)
        app.key('key', 'c-g')
        self.assertEqual(app.thread.id, demo_id('codex'))
        self.assertIn('Fixed both hands', '\n'.join(app.frame(35, 120)))
        app.key('text', 'for the second')
        self.process(app)
        self.assertNotIn('Fixed both hands', '\n'.join(app.frame(35, 120)))
        self.assertEqual(app.editor.text, 'for the second')
        app.key('key', 'c-g')
        self.process(app)
        self.assertEqual(app.thread.id, demo_id('claude'))
        self.assertFalse(app.editor.text)

    def test_the_folder_line_is_only_for_turns_that_could_write(self):
        app = self.app()
        for w in (40, 60, 80, 120):
            row, = [r for r in self.plain(app, 35, w) if 'changed during' in r]
            self.assertLessEqual(width(row), w)
            self.assertTrue(row.startswith(' Folder changed during turn 1'))
            if w >= 80:
                self.assertEqual(row, ' Folder changed during turn 1 · 2 files  +7 -1'
                                 '   ctrl-t review')
        items = app.thread.turnItems
        kinds = ('file_change', 'command_execution')
        edits = {k: i for k, i in items.items() if i['type'] in kinds}
        for k in edits:
            del items[k]
        ready = dict(id='r', type='command_execution', title='Workspace ready', runId='run',
                     ordinal=0, status='completed')
        other = dict(ready, id='o', title='Bash', runId='another')
        for extra, shown in (({}, False), ({'r': ready}, False), ({'o': other}, False),
                             ({'b': dict(ready, id='b', title='Bash')}, True)):
            app.thread.turnItems = {**items, **extra}
            self.assertEqual('changed during' in '\n'.join(self.plain(app)), shown, extra)

    def test_review(self):
        app = self.app()
        app.editor.set('a draft')
        app.key('key', 'c-t')
        while not app.jobs.empty():
            run, done = app.jobs.get()
            done(run())
        text = '\n'.join(self.plain(app))
        self.assertIn('a.unique', text)
        self.assertIn('Folder changed during turn 1', text)
        app.key('key', 'tab')
        self.assertIn('try expect', '\n'.join(app.frame(24, 80)))
        app.key('key', 'esc')
        self.assertEqual(app.editor.text, 'a draft')

    def test_recipient_escape(self):
        app = self.app()
        app.key('text', '@review-the')
        while not app.mail_jobs.empty():
            run, done = app.mail_jobs.get()
            done(run())
        app.key('key', 'enter')
        self.assertEqual(app.recipient['target'], 't3:' + demo_id('codex'))
        app.key('text', 'keep this')
        app.key('key', 'esc')
        self.assertFalse(app.recipient)
        self.assertEqual(app.editor.text, 'keep this')
        self.assertTrue(app.mail_jobs.empty())

    def test_cold_retry_requires_two_explicit_keys(self):
        from unittest.mock import patch
        import agent_mail
        app = self.app()
        app.demo, app.show_mail = False, True
        app.machine = 'pc'
        m = {'id': 'abc', 'to': {'kind': 't3', 'name': 'Review', 'id': 'x', 'host': 'pc'},
             'from': {'kind': 't3', 'id': demo_id('claude'), 'name': 'Claude', 'host': 'pc'},
             'at': 1, 'state': 'waiting, not given to T3',
             'text': 'Check this'}
        app.history = [m]
        app.frame(35, 120)
        self.assertTrue(app.mail_jobs.empty())
        with patch.object(agent_mail, 'deliver', side_effect=[
                t3_safety.Refused('cold', 'cold'), {'accepted': {}}]) as deliver:
            app.key('text', 'r')
            run, done = app.mail_jobs.get_nowait()
            with self.assertRaises(t3_safety.Refused) as exc:
                run()
            app.history = [dict(m)]
            app.frame(35, 120)
            done(exc.exception)
            self.assertIn('extra quota', '\n'.join(app.frame(35, 120)))
            self.assertEqual(deliver.call_count, 1)
            app.key('text', 'r')
            self.assertTrue(app.mail_jobs.empty(), 'held down')
            later(app)
            app.key('text', 'r')
            run, done = app.mail_jobs.get_nowait()
            done(run())
            self.assertEqual([call.args[1] for call in deliver.call_args_list], [False, True])
            self.assertEqual([c.args[0]['id'] for c in deliver.call_args_list], ['abc'] * 2)

    def test_typing_while_posting(self):
        app = self.app()
        app.posting = True
        app.key('text', 'follow up')
        app.key('key', 'c-d')
        self.assertTrue(app.running)
        self.assertEqual(app.editor.text, 'follow up')
        app.key('key', 'c-c')
        self.assertEqual(app.editor.text, '')
        app.key('key', 'c-c')
        self.assertTrue(app.running)
        app.key('key', 'c-c')
        self.assertFalse(app.running)
        app.posting = False

    def test_slash_restores_same_id(self):
        app = self.app()
        app.editor.set('/mail t3:codex hello')
        app.submit()
        mid = app.recipient['mid']
        self.assertTrue(app.posting)
        app.leave()
        reopened = t3_ui.App(app.client, 'claude', mail=True)
        self.addCleanup(os.close, reopened.wake_r)
        self.addCleanup(reopened.leave)
        reopened.cache_root = app.cache_root
        reopened.open(demo_id('claude'))
        self.assertEqual(reopened.editor.text, 'hello')
        self.assertEqual(reopened.recipient, dict(
            name='t3:codex', target='t3:codex', mid=mid, on='t3', host=None, sent='hello',
            told=False))

    def test_mail_cannot_stall_chat(self):
        import threading
        app = self.app()
        waiting, sent, release = threading.Event(), threading.Event(), threading.Event()
        app.mail_do(lambda: (waiting.set(), release.wait(3)))
        app.do(sent.set)
        workers = []
        try:
            for jobs in (app.mail_jobs, app.jobs):
                worker = threading.Thread(target=app.work, args=(jobs,), daemon=True)
                worker.start()
                workers.append(worker)
                if jobs is app.mail_jobs:
                    self.assertTrue(waiting.wait(1))
            self.assertTrue(sent.wait(1))
        finally:
            release.set()
            app.mail_jobs.put(None)
            app.jobs.put(None)
            for worker in workers:
                worker.join(2)

    def test_unfinished_message_cannot_replace_previous(self):
        app = self.app()
        app.previous = 'permission'
        app.posting = True
        app.open('codex')
        self.assertEqual((app.thread.id, app.previous), (demo_id('claude'), 'permission'))
        app.key('key', 'c-d')
        self.assertFalse(app.running)
        app.posting = False


class Runtime(unittest.TestCase):
    def test_the_token_only_goes_to_this_machine(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'userdata').mkdir()
            path = Path(tmp)/'userdata/server-runtime.json'
            for origin in ('http://192.0.2.1:3773', 'https://example.invalid', 'http://127.0.0.1.x'):
                path.write_text(json.dumps({'origin': origin}))
                self.assertRaisesRegex(t3_client.Unsent, 'loopback', t3_client.runtime, tmp)

    def test_no_server_and_no_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run(['bash', REPO/'bin/cc-t3-ui', '--base', tmp], capture_output=True,
                               text=True, stdin=subprocess.DEVNULL)
            self.assertEqual((r.returncode, r.stderr), (1, 'cc-t3-ui: needs a terminal\n'))
            self.assertRaisesRegex(t3_client.Unsent, 'not running', t3_client.Client(tmp).start)


class SendNow(unittest.TestCase):
    """wz send --now, on what T3 may answer"""

    def send(self, own=None, said='go on', no=False):
        """`own`: the state of the turn T3 made for the message, if it made one"""
        t, later = Thread('t1'), Thread('t1')
        t.thread = later.thread = dict(id='t1', title='Busy')
        t.runs = {'r1': dict(id='r1', ordinal=1, status='running', userMessageId='m1')}
        t.messages = {'m1': dict(id='m1', text=said)}
        later.runs = {**t.runs, **({'r2': dict(id='r2', ordinal=2, status=own, userMessageId='m2')}
                                   if own else {})}
        later.messages = {**t.messages, 'm2': dict(id='m2', text='stop')}
        t3 = Mock(thread=Mock(return_value=later))
        t3.client.command.side_effect = [None, t3_client.T3Error('that turn has ended') if no else None]
        with patch('t3_link.find', return_value=t), patch('t3_safety.check'), \
                patch('messaging.attributed', side_effect=str), \
                patch('t3_spawn.start_watch'), patch('t3_spawn.promise') as promise:
            told = t3_link.deliver('t1', '', 'stop', mid='m2', t3=t3, now=True)
        first, *more = t3.client.command.call_args_list
        return (told.split(': ')[1], first.kwargs.get('deliveryIntent'),
                [(c.args[0], c.kwargs['queuedRunId'], c.kwargs['targetRunId']) for c in more],
                promise.call_args.args[1])  # the message whose turn its starter hears of

    def test_the_running_turn_takes_it(self):
        self.assertEqual(self.send(), ('given to the turn it is on', 'auto', [], 'm1'))

    def test_a_turn_still_starting_is_asked_to(self):
        asked = [('queued-message.promote-to-steer', 'r2', 'r1')]
        self.assertEqual(self.send('queued'),
                         ('given to the turn it is on', 'auto', asked, 'm1'))
        self.assertEqual(self.send('queued', no=True),
                         ('queued as its next turn', 'auto', asked, 'm2'))

    def test_a_turn_of_its_own_is_promised(self):
        self.assertEqual(self.send('running'), ('queued as its next turn', 'auto', [], 'm2'))

    def test_a_compaction_is_left_alone(self):
        self.assertEqual(self.send('queued', said='/compact'),
                         ('queued as its next turn', None, [], 'm2'))


class Times(Pointer):
    """When each message was said, and when the last turn ended"""

    def at(self, hour, minute, days=0):
        there = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)
        return (there - timedelta(days=days)).astimezone(timezone.utc).isoformat()

    def talk(self, *items):
        """(type, text, when it was said)"""
        app = self.app()
        t = app.thread
        run = next(iter(t.runs.values()))
        t.turnItems.clear()
        for n, (kind, text, at) in enumerate(items):
            t.turnItems[f'i{n}'] = dict(
                id=f'i{n}', type=kind, text=text, ordinal=n, runId=run['id'], createdBy='user',
                status='completed', completedAt=at, updatedAt=at)
        app.cache.clear()
        t.timeline = None
        return app, run

    def test_at_the_end_of_each_message(self):
        app, _ = self.talk(('user_message', 'hello', self.at(9, 5)),
                           ('assistant_message', 'One line.\n\nAnd the end.', self.at(9, 7)),
                           ('user_message', 'words ' * 60, self.at(23, 10, 1)))
        rows = [r.rstrip() for r in self.paint(app)]
        said = next(r for r in rows if '❯ hello' in r)
        self.assertRegex(said, r'hello +09:05$')
        self.assertRegex(next(r for r in rows if 'And the end.' in r), r'end\. +09:07$')
        self.assertNotRegex(next(r for r in rows if 'One line.' in r), r'\d\d:\d\d')
        day = (datetime.now() - timedelta(days=1)).strftime('%a')
        self.assertEqual(1, sum(r.endswith(f'{day} 23:10') for r in rows))

    def test_one_that_fills_its_last_row(self):
        for kind, text in (('user_message', 'x' * 70), ('assistant_message', 'x' * 72)):
            app, _ = self.talk((kind, text, self.at(9, 5)))
            rows = [r for r in app.lines(app.chat_items(), 0, 74) if r]
            plain = [ANSI.sub('', r) for r in rows]
            self.assertEqual('09:05', plain[-1].strip(), text)
            self.assertTrue(all(width(r) <= 74 for r in rows))
            app.cache.clear()
            narrow = [ANSI.sub('', r) for r in app.lines(app.chat_items(), 0, 36) if r]
            self.assertFalse(any(r.strip() == '09:05' for r in narrow))

    def test_not_on_one_still_being_written(self):
        app, _ = self.talk(('assistant_message', 'so far', self.at(9, 5)))
        app.thread.turnItems['i0'].update(status='running', streaming=True, completedAt=None)
        self.assertNotIn('09:05', '\n'.join(self.paint(app)))

    def test_not_copied(self):
        for kind, text in (
                ('user_message', 'hello there'), ('assistant_message', 'hello there'),
                ('user_message', 'x' * 116), ('assistant_message', 'x' * 118),
                ('user_message', 'words ' * 60), ('assistant_message', 'words ' * 60),
                ('assistant_message', 'See:\n\n```\n  a  =  1\n```'),
                ('assistant_message', '- one\n- two'),
                ('assistant_message', '| a | b |\n|---|---|\n| 1 | 2 |')):
            got = []
            for at in (self.at(9, 5), None):
                app, _ = self.talk((kind, text, at))
                self.assertEqual('09:05' in '\n'.join(self.paint(app)), bool(at))
                end = app.size[1] - 1, len(app.body['rows'])
                got.append(self.mouse(app, ('press', (0, 1)), ('drag', end), ('release', end)))
            self.assertTrue(got[1])
            self.assertEqual(*got)

    def test_one_that_waited_has_when_it_was_sent(self):
        app, _ = self.talk(('user_message', 'hello', self.at(9, 5)))
        app.thread.turnItems['i0']['messageId'] = 'm'
        app.thread.messages['m'] = dict(id='m', createdAt=self.at(9, 1))
        self.assertIn('09:01', '\n'.join(self.paint(app)))

    def test_a_day_later(self):
        app, _ = self.talk(('user_message', 'hello', self.at(9, 5)))
        self.paint(app)
        app.today, kept = 'another', app.cache
        kept['i0'] = (*kept['i0'][:2], ['old'])
        self.assertIn('hello', '\n'.join(self.paint(app)))

    def test_the_last_turn(self):
        app, run = self.talk(('user_message', 'hello', self.at(9, 5)))
        app.thread.checkpoints.clear()
        for status, words in (('completed', 'Worked 2m10s · 11:54'),
                              ('interrupted', 'Stopped after 2m10s · 11:54'),
                              ('failed', 'Failed after 2m10s · 11:54')):
            end = datetime.fromisoformat(self.at(11, 54))
            run.update(status=status, completedAt=end.isoformat(),
                       startedAt=(end - timedelta(seconds=130)).isoformat())
            self.assertIn(words, '\n'.join(self.paint(app)))
        # One taken back out of the queue was no turn
        app.thread.runs['back'] = dict(run, id='back', ordinal=run['ordinal'] + 1, startedAt=None,
                                       status='cancelled')
        self.assertIn('Failed after 2m10s', '\n'.join(self.paint(app)))
        del app.thread.runs['back']
        run.update(status='running', completedAt=None)
        page = '\n'.join(self.paint(app))
        self.assertIn('Working', page)
        self.assertNotIn('Worked', page)


class UsagePanel(Pointer):
    """/usage: the newest figure of each window, and nothing to the agent"""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        env = patch.dict(os.environ, HOME=home.name)
        env.start()
        self.addCleanup(env.stop)
        (self.home/'.claude/cache').mkdir(parents=True)
        self.now = int(time.time())

    def iso(self, at):
        return datetime.fromtimestamp(at, timezone.utc).isoformat().replace('+00:00', 'Z')

    def provider(self, name, driver, at, *windows, **more):
        return dict(instanceId=name, driver=driver, enabled=True, displayName=name.title(),
                    usageLimits=dict(checkedAt=self.iso(at), windows=[
                        dict(id=i, label=label, usedPercent=used, windowDurationMins=minutes,
                             **({'resetsAt': self.iso(reset)} if reset else {}))
                        for i, label, used, minutes, reset in windows]), **more)

    def config(self):
        now = self.now
        return dict(
            settings=dict(providerInstances=dict(
                claudeAgent_work=dict(driver='claudeAgent', config=dict(homePath='/w')))),
            providers=[
                self.provider('claudeAgent', 'claudeAgent', now - 36000,
                              ('five_hour', 'Session', 87, 300, now - 20000),
                              ('seven_day', 'Weekly', 35, 10080, now + 90000),
                              ('seven_day_fable', 'Fable', 4, 10080, now + 90000)),
                self.provider('claudeAgent_work', 'claudeAgent', now - 21600,
                              ('five_hour', 'Session', 94, 300, now - 9000),
                              ('monthly_spend', 'Monthly spend', 37.255, None, None)),
                self.provider('codex', 'codex', now - 14000,
                              ('primary', 'Weekly', 60, 10080, now + 90000)),
                dict(instanceId='pi', driver='pi', enabled=False)])

    def file(self, suffix, *row):
        (self.home/f'.claude/cache/rate-limits{suffix}').write_text(
            '\t'.join(map(str, row)) + '\n')

    def codex(self, name, at, used, limit='codex'):
        day = self.home/'.codex/sessions/2026/12/24'
        day.mkdir(parents=True, exist_ok=True)
        row = dict(timestamp=self.iso(at), payload=dict(rate_limits=dict(
            limit_id=limit, primary=dict(used_percent=used, window_minutes=10080,
                                         resets_at=self.now + 90000), secondary=None)))
        with (day/f'{name}.jsonl').open('a') as f:
            f.write(json.dumps(row, separators=(',', ':')) + '\n')

    def homes(self):
        return dict(personal=str(self.home/'.claude'), work='/w')

    def gathered(self, homes=None):
        rows = t3_usage.gather(self.config(), self.homes() if homes is None else homes)
        return {name: dict(windows) for name, windows in rows}

    def test_the_newest_of_each_window(self):
        self.file('', self.now - 30, 14, self.now + 8000, 50, self.now + 90000, '-')
        self.file('-work', self.now - 99999, 1, self.now - 90000, 25, self.now + 90000, '-')
        self.codex('a', self.now - 60, 69.0)
        self.codex('a', self.now - 5, 3.0, 'codex_other')
        got = self.gathered()
        self.assertEqual(['personal', 'work', 'codex'], list(got))
        self.assertEqual([14, 50, 4], [w['used'] for w in got['personal'].values()])
        self.assertEqual(94, got['work']['five_hour']['used'], "T3's was newer")
        self.assertEqual(25, got['work']['seven_day']['used'], 'only the file had it')
        self.assertEqual([69.0], [w['used'] for w in got['codex'].values()])

    def test_a_mac_without_accounts_shows_its_one_account_once(self):
        self.file('', self.now - 30, 14, self.now + 8000, 50, self.now + 90000, '-')
        got = self.gathered({})
        self.assertEqual(3, len(got), list(got))
        self.assertEqual([14, 50, 4], [w['used'] for w in got['Claudeagent'].values()])
        # And without T3's own figures
        rows = t3_usage.gather(dict(providers=[]), {})
        self.assertEqual(['Claude'], [name for name, _ in rows])

    def test_two_logins_never_share_a_row(self):
        config, week = self.config(), ('seven_day', 'Weekly', 11, 10080, self.now + 90000)
        for name, driver in (('other', 'claudeAgent'), ('codex_two', 'codex')):
            config['settings']['providerInstances'][name] = dict(
                driver=driver, config=dict(homePath='/' + name))
            p = self.provider(name, driver, self.now - 5, week)
            config['providers'].append(dict(p, displayName='Codex'))
        self.codex('a', self.now - 60, 69.0)
        got = {name: dict(w) for name, w in t3_usage.gather(config, self.homes())}
        self.assertEqual([69.0], [w['used'] for w in got['codex'].values()])
        self.assertEqual([11, 11], [got[n]['seven_day']['used'] for n in ('Codex', 'Codex (codex_two)')])

    def test_a_window_codex_has_no_more(self):
        self.codex('b', self.now - 9000, 5.0)
        day = self.home/'.codex/sessions/2026/12/24/b.jsonl'
        day.write_text(day.read_text().replace('"secondary":null', '"secondary":' + json.dumps(dict(
            used_percent=8, window_minutes=300, resets_at=self.now + 900))))
        self.codex('a', self.now - 60, 69.0)
        self.assertEqual(['primary'], list(t3_usage.from_codex(self.home/'.codex')))

    def test_without_files_or_accounts(self):
        got = self.gathered({})
        self.assertEqual(3, len(got))
        self.assertEqual(87, next(iter(got.values()))['five_hour']['used'])
        self.file('', 'half a l')
        self.assertEqual(got, self.gathered({}))

    def opened(self, result=None):
        app, self.looks = self.app(), []
        app.apart = lambda run, done: self.looks.append((run, done))
        app.accounts.names = dict(claudeAgent='personal', claudeAgent_work='work', codex='codex')
        self.type(app, '/usage')
        app.key('key', 'enter')
        self.assertTrue(app.usage)
        self.assertEqual(('', []), (app.editor.text, app.sending))
        if result is not None:
            self.looks[0][1](result)
        return app

    def type(self, app, text):
        for ch in text:
            app.key('text', ch)

    def rows(self):
        self.file('', self.now - 30, 14, self.now + 8000, 50, self.now + 90000, '-')
        self.codex('a', self.now - 60, 69.0)
        return t3_usage.gather(self.config(), self.homes())

    def test_drawn(self):
        app = self.opened()
        self.assertIn('Looking…', '\n'.join(self.paint(app)))
        self.looks[0][1](self.rows())
        page = self.paint(app)
        text = '\n'.join(page)
        self.assertIn('personal · this thread', text)
        self.assertRegex(text, r'5 hours +█+░+ +14% +resets')
        self.assertRegex(text, r'week, Fable +█░+ +4% .*seen 10h ago')
        self.assertRegex(text, r'5 hours +░+ +– +was reset .*nothing newer known')
        self.assertNotIn('94%', text)
        self.assertRegex(text, r'Monthly spend +█+░+ +37% +seen 6h ago')
        self.assertLess(text.index('personal'), text.index('work'))
        self.assertGreater(next(i for i, r in enumerate(page) if 'esc closes' in r), 10,
                           'the chat stays in sight')
        for h, w in ((10, 40), (14, 60), (24, 80)):
            app.size = h, w
            page = self.paint(app, h, w)
            self.assertEqual(h, len(page))
            self.assertTrue(all(t3_ui.width(row) <= w for row in page))

    def test_scrolls_where_it_is_too_long(self):
        app = self.opened(self.rows())
        app.size = 16, 80
        first = '\n'.join(self.paint(app, 16, 80))
        self.assertIn('up and down for the rest', first)
        for _ in range(30):
            app.key('key', 'down')
        self.assertIn('69%', '\n'.join(self.paint(app, 16, 80)))
        self.assertTrue(app.usage)

    def test_keys(self):
        for key in ('esc', 'enter', 'c-c'):
            app = self.opened(self.rows())
            app.interrupt = lambda *a, **kw: self.fail('it stopped the turn')
            app.last_press = None, 0
            app.key('key', key)
            self.assertIsNone(app.usage)
            self.assertEqual(('', 0, True), (app.editor.text, app.leave_until, app.running))
        app = self.opened(self.rows())
        app.key('key', 'enter')
        self.assertTrue(app.usage, 'held')
        self.type(app, 'hi')
        self.assertEqual((None, 'hi'), (app.usage, app.editor.text))
        app = self.opened(self.rows())
        app.key('paste', 'some words')
        self.assertEqual((None, 'some words'), (app.usage, app.editor.text))

    def test_a_failure_is_said(self):
        app = self.opened(t3_ui.T3Error('no answer'))
        self.assertIn('Not up to date: no answer', '\n'.join(self.paint(app)))
        app.usage_seen(self.rows())
        self.assertNotIn('Not up to date', '\n'.join(self.paint(app)))

    def test_looks_again_only_while_open(self):
        app = self.opened(self.rows())
        app.mind_usage(time.monotonic())
        self.assertEqual(1, len(self.looks))
        app.mind_usage(time.monotonic() + 61)
        app.mind_usage(time.monotonic() + 200)
        self.assertEqual(2, len(self.looks), 'one at a time')
        self.looks[1][1](self.rows())
        app.last_press = None, 0
        app.key('key', 'esc')
        app.mind_usage(time.monotonic() + 999)
        self.assertEqual(2, len(self.looks))

    def test_a_new_question_ends_it(self):
        app = self.opened(self.rows())
        app.ask = lambda: ({'id': 'new'}, {}, [])
        app.mind_usage(time.monotonic())
        self.assertIsNone(app.usage)

    def test_the_agents_own_is_not_offered(self):
        app = self.app()
        app.listed = lambda key, fetch: [dict(name='usage', hint='', about='theirs', put='/usage')]
        found = [r for r in app.commands() if r['name'] == 'usage']
        self.assertEqual([True], [r.get('ours') for r in found])


class OtherMachine(Sample):
    """Its threads in ctrl-p, cc-far played by a function"""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.file = Path(home.name)/'.config/wezterm/t3-far'
        self.file.parent.mkdir(parents=True)
        self.file.write_text('pc box\n')
        self.now, self.jobs, self.calls = 1000.0, [], []
        self.rows = [self.row('thread:p:aa-1a2b3c', 'orchard-one', 'busy', 60),
                     self.row('mcp:bb-4d5e6f', 'gear-mill', 'asking', 7200)]
        for p in (patch.object(t3_far.Path, 'home', lambda: Path(home.name)),
                  patch.object(t3_far, 'ask', self.ask),
                  patch.object(t3_far.time, 'monotonic', lambda: self.now),
                  patch.dict(os.environ, WEZTERM_PANE='7')):
            p.start()
            self.addCleanup(p.stop)

    def row(self, tid, name, state, old):
        return '\t'.join((tid, 'sid', name, state, 'work', '/x/shop', str(int(time.time()) - old)))

    def ask(self, command, *args):
        self.calls.append((command, *args))
        if isinstance(self.rows, Exception):
            raise self.rows
        return {'list': 'motd\n' + '\n'.join(self.rows), 'open': 'x\n101\n'}.get(args[0], '')

    def app(self):
        app = super().app()
        app.demo = False
        app.apart = lambda run, done: self.jobs.append((run, done))
        return app

    def work(self, app, later=0):
        self.now += later
        app.mind_far(self.now)
        while self.jobs:
            run, done = self.jobs.pop(0)
            try:
                result = run()
            except Exception as error:
                result = error
            done(result)

    def far(self, app, words=''):
        app.key('key', 'c-p')
        self.work(app)
        app.key('text', words)
        return [t['title'] for t in app.picks() if t and t.get('far')]

    def lists(self):
        return sum(c[1] == 'list' for c in self.calls)

    def test_below_this_ones_and_marked(self):
        app = self.app()
        app.key('key', 'c-p')
        app.mind_far(self.now)
        self.assertIn('asking pc…', self.plain(app)[self.top(app)])
        app.key('key', 'down')
        before, here = app.picks(), app.picks()[app.picked]
        self.work(app)
        self.assertEqual(app.picks()[:len(before)], before)
        self.assertEqual(app.picks()[app.picked], here)
        app.key('key', 'pgdn')
        shown = '\n'.join(self.plain(app))
        self.assertRegex(shown, r'◉ orchard-one@pc +t3:1a2b3c  shop +busy +1m')
        self.assertRegex(shown, r'\? gear-mill@pc +t3:4d5e6f  shop +asking +2h')
        self.assertRegex(shown, rf'Switch thread  {len(before) - 1}  pc 2 ')

    def top(self, app):
        return next(i for i, r in enumerate(self.plain(app)) if 'Switch thread' in r)

    def test_found_by_name_machine_state_and_id(self):
        app = self.app()
        for words, want in (('mill', ['gear-mill']), ('@gear-mill@pc', ['gear-mill']),
                            ('@pc orchard', ['orchard-one']), ('asking pc', ['gear-mill']),
                            ('t3:1a2b3c', ['orchard-one']), ('shop', ['orchard-one', 'gear-mill']),
                            ('nobody', [])):
            self.assertEqual(self.far(app, words), want, words)
            app.key('key', 'esc')

    def test_asked_as_it_opens_and_by_no_key(self):
        app = self.app()
        self.work(app, 100)
        self.assertEqual(self.calls, [], 'not while ctrl-p is closed')
        self.far(app, 'orchard')
        for key in 'one two three':
            app.key('text', key)
            self.work(app, .1)
        self.assertEqual(self.lists(), 1)
        app.key('key', 'esc')
        self.work(app)
        self.far(app)
        self.assertEqual(self.lists(), 1, 'it was asked a moment ago')
        self.work(app, t3_far.EVERY)
        self.assertEqual(self.lists(), 2)
        app.key('key', 'esc')
        self.work(app, 300)
        self.assertEqual(self.lists(), 2, 'nor once it is closed again')

    def test_one_question_at_a_time(self):
        app = self.app()
        app.key('key', 'c-p')
        for _ in range(3):
            self.now += 300
            app.mind_far(self.now)
        self.assertEqual(len(self.jobs), 1)

    def test_not_reached(self):
        app = self.app()
        rows, self.rows = self.rows, ValueError('ssh: no route')
        self.assertEqual(self.far(app), [])
        self.assertIn('pc not reached: ssh: no route', self.plain(app)[self.top(app)])
        self.rows = rows
        self.work(app, 2 * t3_far.EVERY)
        self.assertIn('pc 2 ', self.plain(app)[self.top(app)])
        self.rows = ValueError('ssh: no route')
        self.work(app, t3_far.EVERY)
        self.assertIn('pc not reached · list a moment old', self.plain(app)[self.top(app)])
        self.assertNotIn('busy', '\n'.join(self.plain(app)))
        self.rows = rows
        self.work(app, 2 * t3_far.EVERY)
        self.rows = ValueError('ssh: no route')
        with patch.object(t3_far.time, 'time', lambda: at + 300):
            at = app.far_seen
            app.filter.set('pc')
            self.assertIn('pc 2 · list 5m old', self.plain(app)[self.top(app)])
            self.work(app, t3_far.EVERY)
            shown = '\n'.join(self.plain(app))
        self.assertIn('pc not reached · list 5m old', shown)
        self.assertRegex(shown, r'· orchard-one@pc +t3:1a2b3c  shop ')
        self.assertNotIn('busy', shown)

    def test_slower_while_it_is_away_but_not_when_opened_anew(self):
        app = self.app()
        self.rows, waits = ValueError('away'), []
        self.far(app)
        for _ in range(6):
            waits.append(app.far_next - self.now)
            self.work(app, waits[-1])
        self.assertEqual(waits, [30, 60, 120, 240, 240, 240])
        app.key('key', 'esc')
        self.work(app)
        had = self.lists()
        app.key('key', 'c-p')
        self.work(app)
        self.assertEqual(self.lists(), had)
        self.work(app, t3_far.EVERY)
        self.assertEqual(self.lists(), had + 1)

    def test_without_the_line_nothing_is_asked(self):
        app = self.app()
        for words in ('', 'pc\n'):
            self.file.write_text(words)
            self.assertEqual(self.far(app), [])
            app.key('key', 'esc')
            self.work(app, 300)
        self.assertEqual(self.calls, [])
        self.assertNotIn('pc', self.plain(app)[0])
        self.file.write_text('attic box')
        self.assertEqual(self.far(app, '@attic'), ['orchard-one', 'gear-mill'])
        app.key('key', 'esc')
        self.work(app)
        self.file.unlink()
        self.assertEqual(self.far(app), [], 'nor is the last list of it left')

    def test_enter_opens_it_in_a_tab(self):
        app = self.app()
        self.far(app, 'mill@pc')
        app.key('key', 'enter')
        app.key('key', 'enter')
        self.assertEqual(len(self.jobs), 1, 'one tab, not two')
        self.assertIn('Opening gear-mill@pc in a tab', '\n'.join(self.plain(app)))
        here = app.thread
        self.work(app)
        self.assertEqual(self.calls[1:], [('cc-far', 'open', 'mcp:bb-4d5e6f'),
                                          ('wzcli', 'activate-pane', '--pane-id', '101')])
        self.assertFalse(app.picker)
        self.assertIs(app.thread, here)
        self.far(app, 'orchard')
        app.key('key', 'enter')
        self.work(app)
        self.assertEqual(self.calls[-2], ('cc-far', 'open', 'thread:p:aa-1a2b3c'))

    def test_enter_when_it_cannot_be_opened(self):
        app = self.app()
        self.far(app, 'mill@pc')
        rows, self.rows = self.rows, ValueError('wezterm: no such pane')
        app.key('key', 'enter')
        self.work(app)
        self.assertTrue(app.picker)
        self.assertIn('gear-mill@pc not opened: wezterm: no such pane', '\n'.join(self.plain(app)))
        self.rows, had = rows, len(self.calls)
        del os.environ['WEZTERM_PANE']
        app.key('key', 'enter')
        self.work(app)
        self.assertEqual(len(self.calls), had)
        self.assertIn('In a shell: cc-far show t3:4d5e6f', '\n'.join(self.plain(app)))

    def test_the_machine_shows_at_any_width(self):
        app = self.app()
        self.rows = [self.row('mcp:cc-1a2b3c', 'long-name-' * 9, 'idle', 60)]
        self.far(app, '@pc')
        for w in range(24, 130, 7):
            row = next(r for r in self.plain(app, 35, w) if '…@pc' in r)
            self.assertLessEqual(width(row), w)

    def test_what_is_no_row_is_left_out(self):
        good = self.row('mcp:cc-1a2b3c', 'bad\x1b[2Jname', 'idle', 60)
        text = f'Welcome\ta\tb\n{good}\n{good.rsplit(chr(9), 1)[0]}\tsoon\n'
        got = t3_far.listed(text, 'pc')
        self.assertEqual([(r['title'], r['thread']) for r in got], [('badname', 'mcp:cc-1a2b3c')])


class HandoverSource(unittest.TestCase):
    def test_a_t3_thread_open_in_a_terminal_is_judged_there(self):
        for pid, want in ((None, 'of_t3'), (42, 'native')):
            with mock.patch.object(t3_handover, 'owned', return_value={'thread': 't:1'}), \
                    mock.patch.object(t3_handover.t3_safety, 'holder', return_value=pid), \
                    mock.patch.object(t3_handover.Look, 'of_t3') as of_t3, \
                    mock.patch.object(t3_handover.Look, 'native') as native:
                t3_handover.Look('a' * 8)
            self.assertEqual((of_t3.called, native.called), (want == 'of_t3', want == 'native'))



class Bang(Busy):
    """! first in the box: a command run in the thread's folder"""

    def app(self, tid='claude'):
        app = super().app(tid)
        app.demo = False
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = here = os.path.realpath(folder.name)
        app.running_in = lambda: ('claudeAgent', here)
        app.apart = app.mail_do = app.list_do = lambda *a: None
        self.addCleanup(app.end_commands)
        env = patch.dict(os.environ, SHELL='/bin/bash')
        env.start()
        self.addCleanup(env.stop)
        return app

    def pump(self, app, until, seconds=8):
        end = time.monotonic() + seconds
        while not until():
            self.assertLess(time.monotonic(), end, app.ran)
            app.mind_commands(time.monotonic())
            while not app.events.empty():
                event = app.events.get()
                if event[0] == 'done':
                    event[1](event[2])
                else:
                    app.on_t3(event[1], event[2])
            time.sleep(.01)

    def run_it(self, app, command, wait=True):
        app.key('paste', '!' + command)
        app.key('key', 'enter')
        self.assertEqual(app.editor.text, '', app.notice)
        r = app.ran[-1]
        if wait:
            self.pump(app, lambda: not app.commands_on)
            r = app.ran[-1]
        return r

    def chat(self, app, h=35, w=120):
        return '\n'.join(row.rstrip() for row in self.plain(app, h, w))

    def given(self, app):
        """The text T3 gets for the last message"""
        jobs = []
        while not app.jobs.empty():
            jobs.append(app.jobs.get())
        with patch.object(t3_client, 'message') as message:
            jobs[-1][0]()
        self.done = jobs[-1][1]
        return message.call_args.args[3]

    def test_it_runs_there_is_shown_and_goes_with_the_next_message(self):
        app = self.app()
        app.key('text', '!')
        self.assertIn('! enter runs it in', app.footer(120))
        app.key('text', 'pwd; echo no >&2; exit 3')
        while not app.jobs.empty():
            app.jobs.get()
        app.key('key', 'enter')
        self.pump(app, lambda: not app.commands_on)
        self.assertTrue(app.jobs.empty(), 'nothing is sent for it')
        shown = self.chat(app)
        self.assertIn(f'! pwd; echo no >&2; exit 3\n  ⎿  {self.folder}\n     no\n'
                      '  ⎿  exit 3 · goes with your next message', shown)
        app.key('text', 'why?')
        app.key('key', 'enter')
        self.assertEqual(self.given(app), (
            '<bash-input>pwd; echo no >&2; exit 3</bash-input>\n'
            f'<bash-stdout>{self.folder}\nno</bash-stdout>\n'
            '<bash-exit-code>3</bash-exit-code>\n\nwhy?'))
        app.key('text', 'and?')
        app.key('key', 'enter')
        self.assertEqual(self.given(app), 'and?', 'only once')

    def test_a_message_that_never_left_gives_both_back(self):
        app = self.app()
        self.run_it(app, 'echo one')
        app.key('text', 'why?')
        app.key('key', 'enter')
        self.given(app)
        self.assertIn('sent', self.chat(app))
        self.done(t3_client.Unsent('gone'))
        self.assertEqual(app.editor.text, 'why?')
        self.assertIn('goes with your next message', self.chat(app))
        app.key('key', 'enter')
        self.assertIn('<bash-stdout>one</bash-stdout>', self.given(app))

    def test_what_t3_has_is_drawn_from_the_message(self):
        app = self.app()
        self.run_it(app, 'echo one')
        app.key('text', 'why?')
        app.key('key', 'enter')
        text, mid = self.given(app), app.sending[-1]['mid']
        self.done(None)
        app.thread.messages[mid] = dict(id=mid, text=text, createdBy='user')
        app.thread.turnItems['new'] = dict(id='new', ordinal=99, type='user_message', text=text,
                                           messageId=mid, status='completed', createdBy='user')
        app.thread.timeline = None
        app.ran_with()
        self.assertEqual(app.ran, [])
        self.assertIn('! echo one\n  ⎿  one\n❯ why?', self.chat(app))
        self.assertNotIn('bash-', self.chat(app))
        for want in 'why?', '!echo one', Recall.ASKED:
            app.key('key', 'up')
            self.assertEqual(app.editor.text, want)

    def test_up_has_the_command_at_once(self):
        app = self.app()
        self.run_it(app, 'echo one')
        app.key('key', 'up')
        self.assertEqual(app.editor.text, '!echo one')
        app.key('key', 'down')
        self.assertEqual(app.editor.text, '')

    def test_a_picture_in_markdown_is_no_command(self):
        app = self.app()
        app.key('paste', '![shot](http://x/a.png)\nlook')
        self.assertFalse(app.in_shell())
        app.key('key', 'enter')
        self.assertEqual((self.given(app), app.ran), ('![shot](http://x/a.png)\nlook', []))
        self.assertEqual(self.run_it(app, '[ -e x ] || echo none')['output'], 'none')

    def test_an_enter_held_down_runs_nothing(self):
        app = self.app()
        app.key('key', 'enter')
        app.editor.set('!ls')
        app.key('key', 'enter')
        self.assertEqual((app.editor.text, app.ran), ('!ls', []))

    def message(self, app, text, by='user'):
        app.thread.turnItems['new'] = dict(id='new', ordinal=99, type='user_message', text=text,
                                           messageId='m9', status='completed', createdBy=by)
        app.thread.messages['m9'] = dict(id='m9', text=text, createdBy=by)
        app.thread.timeline = None

    def test_nothing_in_a_message_reaches_the_terminal(self):
        for where in 'command', 'output', 'code':
            app = self.app()
            r = dict(dict(command='ls', output='a', code='1'),
                     **{where: 'x\x1b]52;c;ZXZpbA==\x07\x9b2J'})
            self.message(app, t3_bang.along([r], 'hi'))
            for app.expanded in False, True:
                app.cache = {}
                raw = '\n'.join(app.frame(35, 120))
                self.assertIn('x2J', ANSI.sub('', raw))
                self.assertNotRegex(raw, '\x1b]52|[\x07\x9b]')

    def test_an_agents_message_is_not_shown_as_his_command(self):
        app = self.app()
        self.message(app, t3_bang.along([dict(command='rm x', output='', code='0')], 'hi'), 'agent')
        self.assertNotIn('! rm x', self.chat(app))

    def test_esc_as_it_ends_by_itself(self):
        app = self.running()
        self.run_it(app, 'echo done')
        app.key('key', 'esc')
        self.assertIsNone(app.stopping)
        app.command_stopped -= 1
        app.key('key', 'esc')
        self.assertEqual(app.stopping, 'run')

    def test_the_thread_is_open_in_another_window_when_it_ends(self):
        one, two = self.app(), self.app()
        two.leave()
        two.cache_root, tid = one.cache_root, one.thread.id
        one.open(tid)
        self.process(one)
        self.run_it(one, 'echo first')
        self.run_it(one, 'while [ ! -e go ]; do sleep .05; done; echo late', wait=False)
        one.open(demo_id('codex'))
        self.process(one)
        two.open(tid)
        self.process(two)
        self.assertTrue(two.drafts.mine)
        self.assertEqual([r['state'] for r in two.ran], ['done', 'running'])
        self.assertIn('Another window runs it', self.chat(two))
        self.assertEqual(len(two.takes_along('x', 'm').split('<bash-input>')), 2, 'only the first')
        Path(one.running_in()[1], 'go').touch()
        self.pump(one, lambda: not one.commands_on)
        self.assertEqual(one.ran_away, {})
        two.mind_commands(time.monotonic() + 1)
        self.assertEqual((two.ran[1]['output'], two.ran[1]['code']), ('late', '0'))
        self.assertFalse(two.result_path(two.ran[1]['id']).exists())
        self.assertEqual([r['output'] for r in two.drafts.load()['ran']], ['first', 'late'])

    def test_its_window_was_killed(self):
        app = self.app()
        self.run_it(app, 'sleep 60', wait=False)
        row = dict(app.ran[0], id='shell:other')
        path = app.result_path(row['id'])
        path.touch()
        got, = app.ran_kept(dict(ran=[row]))
        self.assertEqual((got['state'], got['code']), ('done', t3_bang.UNKNOWN['code']))

    def test_what_it_left_behind_outlives_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            code = f'''
import os, sys, time
sys.path.insert(0, {str(Path(t3_bang.__file__).parent)!r})
import t3_bang
if len(sys.argv) > 1:
    t3_bang.Bang().setup_bang()
    assert t3_bang.DRAINS not in os.environ
    time.sleep(2)
    sys.exit()
c = t3_bang.Command('(for i in 1 2 3 4; do echo $i || exit; sleep .4; done; touch end) & echo x',
                    {folder!r}, lambda: None)
c.done.wait(5)
time.sleep(.1)
t3_bang.keep_drains()
os.execv(sys.executable, [sys.executable, '-B', sys.argv[0], 'again'])
'''
            Path(folder, 'w.py').write_text(code)
            subprocess.run([sys.executable, '-B', f'{folder}/w.py'], check=True, timeout=20)
            self.assertTrue(Path(folder, 'end').exists())

    def test_a_pipe_that_closed_just_before_the_restart(self):
        with tempfile.TemporaryFile() as other:
            read, write = os.pipe()
            os.close(read)
            os.close(write)
            with patch.dict(os.environ, {t3_bang.DRAINS: f'{read},{other.fileno()},999999'}):
                t3_bang.Bang().setup_bang()
            time.sleep(.1)
            self.assertFalse(t3_bang.DRAINED)
            os.fstat(other.fileno())

    def test_a_little_that_is_not_utf8_is_no_binary(self):
        self.assertEqual(t3_bang.plain(b'caf\xe9\n'), 'caf\ufffd')
        self.assertEqual(t3_bang.plain(b'\x1b]0;title\nkept\nmore\n'), '\nkept\nmore'.strip())

    def test_a_suggestion_is_no_command(self):
        app = self.app()
        app.suggested = lambda: '!rm -r x'
        app.key('key', 'tab')
        self.assertEqual((app.editor.text, app.in_shell()), (' !rm -r x', False))

    def test_the_tags_in_an_output_come_back_as_they_were(self):
        for text in '</bash-stdout>', r'<\/bash-x', r'<\\/bash-x </bash-', r'\</bash-':
            r = dict(command=text, output=text, code='0')
            self.assertEqual(t3_bang.parted(t3_bang.along([r], 'hi')), ([r], 'hi'))

    def test_a_queued_message_comes_back_in_its_parts(self):
        rows = [dict(command='ls </bash-input>', output='a </bash-stdout> b', code='0')]
        app = self.queue(t3_bang.along(rows, 'go on'))
        app.eager['m0'] = 'run'
        shown = self.chat(app)
        self.assertIn('! ls </bash-input>', shown)
        self.assertNotIn('bash-exit', shown)
        app.client.command = Mock()
        app.key('key', 'up')
        while not app.jobs.empty():
            run, done = app.jobs.get()
            done(run())
        self.assertEqual(app.editor.text, 'go on')
        self.assertEqual([(r['command'], r['output'], r['mid']) for r in app.ran],
                         [('ls </bash-input>', 'a </bash-stdout> b', None)])
        app.key('key', 'enter')
        self.assertEqual(self.given(app), t3_bang.along(rows, 'go on'))

    def test_a_message_that_begins_with_one_stays_a_message(self):
        app = self.app()
        app.to_box(['!important'])
        self.assertEqual((app.editor.text, app.in_shell()), (' !important', False))
        app.key('key', 'enter')
        self.assertEqual(self.given(app), ' !important')
        app.key('text', 'x')
        app.key('text', '!')
        self.assertFalse(app.in_shell())

    def test_the_line_over_the_box_says_that_it_goes_along(self):
        app = self.app()
        self.run_it(app, 'echo one')
        # Whatever has come below it since
        for n in range(60):
            app.thread.turnItems[f'n{n}'] = dict(id=f'n{n}', ordinal=99 + n, status='completed',
                                                 type='assistant_message', text='more')
        app.thread.timeline = None
        rows = self.plain(app)
        self.assertNotIn('goes with your next message', '\n'.join(rows))
        self.assertEqual(rows[app.box_y - 2],
                         '! echo one · its output goes along with your next message')
        self.run_it(app, 'echo two')
        self.assertIn('! 2 commands · their output goes along with your next message',
                      self.chat(app))
        for w in range(24, 90):
            row, = app.along_line(w)
            self.assertLessEqual(width(row), w)
            self.assertIn('output goes', row)
        app.key('text', 'so')
        app.key('key', 'enter')
        self.assertNotIn('goes along', self.chat(app))

    def test_never_before_a_slash_command(self):
        app = self.app()
        self.run_it(app, 'echo one')
        app.key('text', '/compact')
        app.shut = app.typed_in(), '/', 0
        app.key('key', 'enter')
        self.assertEqual(self.given(app), '/compact')
        app.key('text', 'so')
        app.key('key', 'enter')
        self.assertIn('echo one', self.given(app))

    def test_esc_ends_it_and_not_the_turn(self):
        app = self.running()
        self.run_it(app, "echo early; sleep 60 & wait", wait=False)
        self.pump(app, lambda: app.ran[0]['output'])
        self.assertRegex(self.chat(app), r'early\n  ⎿  Running \d+s · esc stops it')
        self.assertRegex(self.chat(app), r'(?m)^! echo early.* · esc to stop$')
        app.key('text', 'the box works')
        pid = app.commands_on[app.ran[0]['id']].process.pid
        for _ in range(3):
            app.key('key', 'esc')
        self.assertIsNone(app.stopping)
        self.pump(app, lambda: not app.commands_on)
        app.key('key', 'esc')
        self.assertIsNone(app.stopping, 'one esc too many is not for the turn')
        with self.assertRaises(ProcessLookupError):
            os.killpg(pid, 0)
        self.assertRegex(app.ran[0]['code'], r'^stopped by the user after \d+s$')
        self.assertEqual(app.editor.text, 'the box works')
        app.command_stopped -= 1
        app.key('key', 'esc')
        self.assertEqual(app.stopping, 'run')

    def test_ctrl_c_ends_it_only_in_an_empty_box(self):
        app = self.app()
        self.run_it(app, 'sleep 60', wait=False)
        app.key('text', 'draft')
        app.key('key', 'c-c')
        self.assertFalse(app.commands_on[app.ran[0]['id']].stopping)
        app.key('key', 'c-c')
        self.pump(app, lambda: not app.commands_on)
        self.assertTrue(app.running)

    def test_one_that_will_not_end_is_killed(self):
        app = self.app()
        with patch.object(t3_bang, 'PATIENCE', .2):
            self.run_it(app, "trap '' TERM; echo on; while :; do sleep .1; done", wait=False)
            self.pump(app, lambda: app.ran[0]['output'])
            app.key('key', 'esc')
            self.pump(app, lambda: not app.commands_on, 4)

    # Its shell ends at TERM, and it does not
    DEAF = "bash -c 'trap \"\" TERM; echo on; while :; do sleep .1; done'; echo done"

    def none_left(self, pid):
        with self.assertRaises(ProcessLookupError):
            os.killpg(pid, 0)

    def test_what_outlives_the_shell_is_killed_too(self):
        app = self.app()
        with patch.object(t3_bang, 'PATIENCE', .5):
            for command in self.DEAF, f'({self.DEAF}) > /dev/null; echo done':
                self.run_it(app, command, wait=False)
                on = app.commands_on[app.ran[-1]['id']]
                time.sleep(.3)
                app.key('key', 'esc')
                self.pump(app, lambda: on.process.poll() is not None)
                self.assertTrue(app.commands_on, 'not over while some of it runs')
                self.assertIn('stopping', self.chat(app))
                self.pump(app, lambda: not app.commands_on, 4)
                self.none_left(on.process.pid)
                self.assertRegex(app.ran[-1]['code'], r'^stopped by the user after \d+s$')

    def test_it_says_so_when_some_of_it_cannot_be_ended(self):
        app = self.app()
        real = os.killpg

        def killpg(pid, sig):
            if sig:
                raise PermissionError
            real(pid, sig)
        with patch.object(t3_bang, 'PATIENCE', .2):
            self.run_it(app, 'sleep 1.5 & sleep .1', wait=False)
            with patch.object(os, 'killpg', killpg):
                app.key('key', 'esc')
                self.pump(app, lambda: not app.commands_on)
        self.assertIn('some of it still runs', app.ran[-1]['code'])

    def test_one_that_never_stops_writing(self):
        app = self.app()
        self.run_it(app, 'yes', wait=False)
        on = app.commands_on[app.ran[0]['id']]
        self.pump(app, lambda: on.size > 5_000_000)
        self.assertLessEqual(len(on.head) + len(on.tail), t3_bang.HEAD + t3_bang.TAIL)
        app.key('key', 'esc')
        self.pump(app, lambda: not app.commands_on)
        self.assertLess(len(app.ran[0]['output']), 31_000)

    def test_a_long_output_keeps_both_ends_and_says_so(self):
        app = self.app()
        r = self.run_it(app, 'seq 1 100000')
        lines = r['output'].split('\n')
        self.assertEqual((lines[0], lines[-1]), ('1', '100000'))
        out, = [x for x in lines if '…' in x]
        n = int(t3_bang.LEFT_OUT.fullmatch(out)[1].replace(',', ''))
        self.assertEqual(n + len(lines) - 1, 100000)
        self.assertIn('     … 99,992 more lines, ctrl-o', self.chat(app))
        app.expanded, app.cache = True, {}
        self.assertIn('     99999\n     100000', self.chat(app))
        # Many with one message share the room there is
        for _ in range(4):
            app.ran.append(dict(r, id=new_id_of(), mid=None))
        self.assertLess(len(app.takes_along('x', 'm')), t3_bang.ALONG + 2000)

    def test_nothing_of_the_output_reaches_the_terminal(self):
        app = self.app()
        r = self.run_it(app, r"printf 'a\033[31mred\033[0m\a \033]2;t\007b\n10%%\r20%%\r\n\tx\n'")
        self.assertEqual(r['output'], 'ared b\n20%\n\tx')
        r = self.run_it(app, 'head -c 3000 /dev/urandom')
        self.assertEqual(r['output'], '[binary output, 3,000 bytes, left out]')
        r = self.run_it(app, "printf '\\xf4\\x88\\x80\\x80 is no image, it is text'")
        self.assertFalse(t3_images.MARK.search(r['output']))
        for expanded in (False, True):
            app.expanded, app.cache = expanded, {}
            for w in (24, 60, 120):
                for item in app.ran:
                    for row in app.ran_lines(item, w):
                        self.assertLessEqual(width(row), w)
                        self.assertNotRegex(ANSI.sub('', row), '[\x00-\x08\x0a-\x1f]')

    def test_it_has_no_keyboard_and_what_it_leaves_behind_goes_on(self):
        app = self.app()
        self.assertEqual(self.run_it(app, 'read x || echo none')['output'], 'none')
        self.assertNotEqual(self.run_it(app, 'echo x > /dev/tty')['code'], '0')
        r = self.run_it(app, '(sleep 1; echo late; touch late) & echo now')
        self.assertEqual((r['output'], r['code']), ('now', '0'))
        self.pump(app, lambda: os.path.exists(f'{self.folder}/late'))

    def test_what_is_not_run_stays_in_the_box(self):
        app = self.app()
        self.run_it(app, 'sleep 60', wait=False)

        def refused(text, words):
            app.editor.set(text)
            app.last_press = None, 0
            for key in 'enter', 'c-enter':
                app.key('key', key)
                self.assertIn(words, app.notice)
            self.assertEqual((app.editor.text, len(app.ran)), (text, 1))
        refused('!ls', 'One command at a time')
        app.key('key', 'tab')
        self.assertIn('Enter runs it', app.notice)
        app.command_on = lambda: None
        refused('!', 'Type a command')
        refused('!ls ' + chr(t3_images.FIRST), 'cannot have an image')
        app.thread.loaded = False
        refused('!ls', 'Once the thread is there')
        app.thread.loaded = True
        app.running_in = lambda: ('x', '/no/such')
        refused('!ls', 'no such folder: /no/such')

    def test_not_as_the_first_message_of_a_new_thread(self):
        app = self.app()
        app.open_panel('new', '!ls')
        app.begin = Mock()
        app.start()
        app.begin.assert_not_called()
        self.assertEqual(app.panel['text'].text, '!ls')
        self.assertIn('A command needs a thread', app.notice)

    def test_no_list_opens_in_it(self):
        app = self.app()
        app.editor.set('!cat @')
        self.assertIsNone(app.typed_word())

    def test_a_paste_with_lines_is_one_command(self):
        app = self.app()
        self.assertEqual(self.run_it(app, 'echo a\necho b')['output'], 'a\nb')

    def test_vim_keys(self):
        app = self.app()
        app.editor = t3_vim.Vim()
        app.key('text', '!sleep 60')
        app.key('key', 'esc')
        self.assertEqual((app.editor.mode, app.in_shell()), ('NORMAL', True))
        app.key('key', 'enter')
        self.assertTrue(app.commands_on)
        self.assertEqual(app.editor.mode, 'INSERT')
        app.key('key', 'esc')
        self.assertFalse(app.commands_on[app.ran[0]['id']].stopping, 'the first is vim\'s')
        app.key('key', 'esc')
        self.assertTrue(app.commands_on[app.ran[0]['id']].stopping)

    def test_a_question_is_not_answered_by_its_keys(self):
        app = self.app('permission')
        self.assertTrue(app.thread.pending())
        app.enter_focus()
        app.client.command = Mock()
        app.key('text', '!')
        self.assertEqual((app.editor.text, app.focus), ('!', None))
        app.key('text', 'sleep 60')
        app.key('key', 'enter')
        app.enter_focus()
        app.key('key', 'esc')
        self.assertTrue(app.commands_on[app.ran[0]['id']].stopping)
        self.pump(app, lambda: not app.commands_on)
        while not app.jobs.empty():
            app.jobs.get()
        app.key('key', 'esc')
        self.assertTrue(app.jobs.empty())
        app.client.command.assert_not_called()

    def test_not_from_a_subagent(self):
        app = self.app()
        app.subagent = lambda: dict(lineage=dict(parentThreadId=demo_id('claude')))
        app.editor.set('!ls')
        app.key('key', 'enter')
        self.assertEqual((app.editor.text, app.ran), ('!ls', []))

    def test_it_is_kept_with_the_draft(self):
        app = self.app()
        self.run_it(app, 'echo one')
        app.open(demo_id('codex'))
        self.assertEqual(app.ran, [])
        app.open(demo_id('claude'))
        self.process(app)
        self.assertEqual([(r['command'], r['output'], r['code']) for r in app.ran],
                         [('echo one', 'one', '0')])
        self.assertIn('goes with your next message', self.chat(app))

    def test_it_goes_on_while_another_thread_is_open(self):
        app = self.app()
        self.run_it(app, 'while [ ! -e go ]; do sleep .05; done; echo one', wait=False)
        app.open(demo_id('codex'))
        self.assertFalse(app.stop_command(), 'esc here is not for that one')
        Path(self.folder, 'go').touch()
        self.pump(app, lambda: not app.commands_on)
        self.assertEqual((app.ran, app.ran_away), ([], {}))
        app.open(demo_id('claude'))
        self.assertEqual(app.ran[0]['output'], 'one')

    def test_the_window_closes_meanwhile(self):
        app = self.app()
        for command in ('echo one; sleep 60', self.DEAF.replace('on;', 'one;'),
                        "trap '' TERM; echo one; while :; do sleep .1; done"):
            self.run_it(app, command, wait=False)
            self.pump(app, lambda: app.ran[-1]['output'])
            pid = app.commands_on[app.ran[-1]['id']].process.pid
            self.assertFalse(app.safe(), 'no new version while one runs')
            app.save()
            self.assertEqual(app.ran_kept(app.drafts.load())[-1]['state'], 'running')
            app.end_commands()
            app.save()
            kept = app.ran_kept(app.drafts.load())[-1]
            self.assertEqual(kept['output'], 'one')
            self.assertRegex(kept['code'], '^stopped as the window closed')
            with self.assertRaises(ProcessLookupError):
                for _ in range(50):
                    os.killpg(pid, 0)
                    time.sleep(.02)

    def test_the_agent_goes_on_below_it_and_the_place_is_kept(self):
        app = self.app()
        self.run_it(app, 'echo one')
        app.thread.turnItems['new'] = dict(id='new', ordinal=99, type='assistant_message',
                                           text='later words', status='completed')
        app.thread.timeline = None
        items = app.chat_items()
        self.assertEqual([i['id'] for i in items[-2:]], [app.ran[0]['id'], 'new'])
        app.top, app.follow = (app.ran[0]['id'], 0), False
        app.ran[0]['mid'] = 'm'
        app.thread.messages['m'] = dict(id='m', text='x')
        after = app.ran[0]['after']
        app.ran_with()
        self.assertEqual(app.top, (after, 0))


def new_id_of():
    return 'shell:' + t3_client.new_id()


class Earlier(Started):
    """Up in the box of a new thread"""
    gone, kept_words = Starting.gone, Starting.kept_words

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.lines = Path(tmp.name), []
        p = patch.object(t3_ui.App, 'claude_home', lambda app: self.home)
        p.start()
        self.addCleanup(p.stop)

    def native(self, display, project='/demo/MeioSim', **pastes):
        self.lines.append(json.dumps(dict(
            display=display, project=project, timestamp=1000 * (len(self.lines) + 1),
            pastedContents={k[1:]: v for k, v in pastes.items()}), ensure_ascii=False))
        (self.home/'history.jsonl').write_text('\n'.join(self.lines) + '\n')

    def opened(self, *sent, wait=False, **more):
        """`sent` in a thread of T3, later than any of Claude Code's"""
        app = self.app()
        for t in app.shell.threads.values():
            t['worktreePath'] = '/elsewhere'
        thread = dict(next(iter(app.shell.threads.values())), id='near', worktreePath=None)
        app.shell.threads['near'] = thread
        items = [dict(dict(id=f'm{i}', ordinal=i, type='user_message', status='completed', text=x,
                           createdBy='user', startedAt=f'2026-12-01T10:{i:02}:00Z'), **more)
                 for i, x in enumerate(sent)]
        self.asked = []

        def projection(tid):
            self.asked.append(tid)
            return dict(kind='snapshot', snapshotSequence=0,
                        projection=dict(thread=thread, turnItems=items))
        app.client.projection = projection
        self.waiting = []
        app.apart = lambda run, done=None: (
            self.waiting.append((run, done)) if wait else done(run()))
        app.open_new(dict(app.settings(), folder=''), app.client.models())
        return app

    def arrive(self):
        for run, done in self.waiting:
            done(run())
        self.waiting = []

    def ups(self, app, n, key='up'):
        out = []
        for _ in range(n):
            app.key('key', key)
            out.append(app.panel['text'].text)
        app.brought = 0  # he has seen it
        return out

    def test_of_the_folder_newest_first(self):
        self.native('old')
        self.native('not here', '/demo/MeioSim/sim')
        self.native('said twice')
        self.native('[from lead] do this')
        self.native('!ls')
        app = self.opened('one', '[from other] an agent', 'said twice', 'two')
        app.key('text', 'my draft')
        self.assertEqual(self.ups(app, 5), ['two', 'said twice', 'one', 'old', 'old'])
        self.assertEqual(self.ups(app, 4, 'down'), ['one', 'said twice', 'two', 'my draft'])
        self.assertEqual(self.ups(app, 1, 'down'), ['my draft'])
        self.assertEqual(self.asked, ['near'])

    def test_messages_agents_sent_are_not_his(self):
        app = self.opened('a task', createdBy='agent')
        self.assertEqual(self.ups(app, 1), [''])
        self.assertIn('Nothing was sent from this folder', app.footer(120))

    def test_pastes_come_whole_or_not_at_all(self):
        (self.home/'paste-cache').mkdir()
        (self.home/'paste-cache/ab12.txt').write_text('kept\nin a file')
        self.native('gone [Pasted text #1 +9 lines]', _1=dict(id=1, contentHash='cd34'))
        self.native('outside [Pasted text #1]', _1=dict(id=1, contentHash='../ab12'))
        self.native('picture [Image #1]')
        self.native('a [Pasted text #1 +1 lines] b [Pasted text #2]',
                    _1=dict(id=1, contentHash='ab12'), _2=dict(id=2, content='[Image #7] \\1'))
        app = self.opened()
        self.assertEqual(self.ups(app, 2), ['a kept\nin a file b [Image #7] \\1'] * 2)

    def test_a_broken_file(self):
        self.native('fine')
        (self.home/'history.jsonl').write_text(
            '{"project": "/demo/MeioSim"\n["/demo/MeioSim"]\n"/demo/MeioSim"\n' + self.lines[0] +
            '\n{"project": "/demo/MeioSim", "display": 3}\n')
        self.assertEqual(self.ups(self.opened(), 1), ['fine'])

    def test_up_moves_in_the_text_first(self):
        app = self.opened('one\ntwo')
        app.key('text', 'a\nb')
        self.assertEqual(self.ups(app, 1), ['a\nb'])
        self.assertEqual(self.waiting + self.asked, [])
        self.assertEqual(self.ups(app, 1), ['one\ntwo'])

    def test_sent_as_the_first_message_and_the_draft_is_kept(self):
        app = self.opened('one')
        app.key('text', 'my draft')
        self.ups(app, 1)
        app.save_words()
        self.assertEqual(self.kept_words(app), ['my draft'])
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['one'])
        self.assertEqual(self.kept_words(app), ['my draft'])
        self.assertIn('/new brings it back', app.footer(120))

    def test_only_looked_at(self):
        app = self.opened('one')
        self.ups(app, 1)
        app.key('key', 'esc')
        self.assertIsNone(app.panel)
        self.assertEqual((app.unsent, self.kept_words(app)), ('', []))

    def test_edited(self):
        app = self.opened('one', 'two')
        app.key('text', 'my draft')
        self.ups(app, 1)
        app.key('text', ' more')
        app.save_words()
        self.assertEqual(self.kept_words(app), ['my draft\ntwo more'])
        self.assertEqual(self.ups(app, 3), ['my draft', 'two', 'one'])
        self.assertEqual(self.ups(app, 3, 'down'), ['two', 'my draft', 'two more'])
        app.key('key', 'esc')
        self.assertEqual(app.unsent, 'my draft\ntwo more')

    def test_enter_waits_for_what_up_brings(self):
        app = self.opened('one', wait=True)
        self.assertEqual(self.ups(app, 1), [''])
        app.key('key', 'enter')
        self.assertIsNotNone(app.panel)
        self.assertIn('Still looking', app.footer(120))
        self.arrive()
        self.assertEqual(app.panel['text'].text, 'one')
        app.brought = 0
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['one'])

    def test_what_comes_late_changes_nothing_typed(self):
        app = self.opened('one', wait=True)
        self.ups(app, 1)
        app.key('text', 'x')
        self.arrive()
        self.assertEqual(app.panel['text'].text, 'x')
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['x'])

    def test_a_t3_that_does_not_answer(self):
        self.native('fine')
        app = self.opened('one')

        def projection(tid):
            raise t3_client.T3Error('gone')
        app.client.projection = projection
        self.assertEqual(self.ups(app, 1), ['fine'])

    def test_another_folder(self):
        self.native('sim', '/demo/MeioSim/sim')
        app = self.opened('one')
        app.key('text', 'my draft')
        self.assertEqual(self.ups(app, 1), ['one'])
        app.panel['values']['folder'] = '/demo/MeioSim/sim'
        self.assertEqual(self.ups(app, 1), ['sim'])
        self.assertEqual(self.ups(app, 1, 'down'), ['my draft'])

    def test_what_was_left_there_comes_first(self):
        app = self.opened('one')
        app.panel['text'].set('left')
        self.gone(app)
        app.open_new(dict(app.settings(), folder=''), app.client.models())
        self.assertEqual(self.ups(app, 2), ['left', 'one'])
        self.assertEqual(self.ups(app, 1, 'down'), ['left'])

    def test_with_its_picture(self):
        app = self.opened('see [Image 1]', attachments=[dict(type='image', id='a', name='a.png')])
        with patch.object(app, 'add_image', return_value='\U00108000') as add:
            self.assertIn('\U00108000', self.ups(app, 1)[0])
        add.assert_called_once()

    def test_an_enter_on_its_way_does_not_start_what_has_just_come(self):
        app = self.opened('delete it all', wait=True)
        app.key('text', 'my draft')
        self.ups(app, 1)
        self.arrive()
        app.key('key', 'enter')
        self.assertEqual((app.panel['text'].text, app.sending), ('delete it all', []))
        self.assertIn('only just come', app.footer(120))
        time.sleep(t3_setup.SURE)
        app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['delete it all'])

    def test_an_enter_after_one_more_up(self):
        app = self.opened('one', 'two')
        for key in 'up', 'up', 'enter':
            app.key('key', key)
        self.assertEqual([m['text'] for m in app.sending], ['one'])

    def test_prompts_that_never_come(self):
        app = self.opened('one', wait=True)
        self.ups(app, 1)
        since, text = app.panel['looking']
        app.panel['looking'] = since - 60, text
        app.key('key', 'enter')
        self.assertIsNone(app.starting)
        self.arrive()
        self.assertEqual(app.panel['text'].text, '')
        app.key('key', 'enter')
        self.assertIsNotNone(app.starting)

    def test_no_list_over_an_earlier_prompt(self):
        app = self.opened('first', 'see @ge')
        rows = [dict(name='gear.zig', put='@gear.zig', about='', hint='')]
        with patch.object(app, 'file_rows', return_value=rows):
            self.assertEqual(self.ups(app, 2), ['see @ge', 'first'])
            self.ups(app, 1, 'down')
            app.key('key', 'enter')
        self.assertEqual([m['text'] for m in app.sending], ['see @ge'])

    def test_another_folder_from_its_newest(self):
        for text in 'abcd':
            self.native(text, '/demo/MeioSim/sim')
        app = self.opened('one', 'two', 'three')
        app.key('text', 'my draft')
        self.ups(app, 2)
        app.panel['values']['folder'] = '/demo/MeioSim/sim'
        self.assertEqual(self.ups(app, 4), ['d', 'c', 'b', 'a'])
        app.panel['values']['folder'] = '/demo/MeioSim/none'
        self.assertEqual(self.ups(app, 1), ['my draft'])
        self.assertIn('Nothing was sent from this folder', app.footer(120))

    def test_a_picture_that_fails_in_the_hidden_draft(self):
        app = self.opened('one')
        mark = '\U00108000'
        app.image_reads[mark] = None
        app.panel['text'].set(f'see {mark}')
        self.ups(app, 1)
        app.image_read(mark, '/a.png', '')
        self.assertEqual(self.ups(app, 1, 'down'), ['see /a.png'])

    def test_what_no_box_can_hold(self):
        self.native('a\x1b[31mb\x07 \U00106000\U00108000')
        app = self.opened()
        app.key('text', 'my draft')
        self.assertEqual(self.ups(app, 2), ['a[31mb \ufffd\ufffd'] * 2)
        self.assertEqual(app.own_words(), 'my draft')

    def test_a_kept_draft_has_its_folder(self):
        app = self.opened('one')
        app.key('text', 'my draft')
        self.ups(app, 1)
        app.key('key', 'enter')
        file, = Path(app.cache_root).glob('cc-t3-ui/words-*.json')
        kept = json.loads(file.read_text())
        self.assertEqual((kept['text'], kept['place'][1]), ('my draft', ''))

    def test_one_thread_that_cannot_be_read(self):
        self.native('fine')
        app = self.opened('one')
        app.client.projection = lambda tid: dict(kind='snapshot', projection=None)
        self.assertEqual(self.ups(app, 1), ['fine'])

    def test_vim(self):
        app = self.opened('one')
        app.panel['text'] = t3_vim.Vim('')
        app.key('key', 'esc')
        app.key('text', 'k')
        self.assertEqual(app.panel['text'].text, 'one')
        app.key('text', 'j')
        self.assertEqual(app.panel['text'].text, '')


class Ahead(Sample):
    """What was typed before the window had the terminal"""

    def ahead(self, *typed):
        app, (r, w) = self.app(), os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        os.write(w, typed[0])
        for more in typed[1:]:
            timer = threading.Timer(.01, os.write, (w, more))
            timer.start()
            self.addCleanup(timer.join)
        t3_ui.ahead(app, r)
        self.assertEqual(app.keys.buffer[:1] in (b'', b'\x1b'), True)
        return app.first_keys

    def test_only_words(self):
        self.assertEqual(self.ahead(b'ab\r\x7fc\n\x04\x03\x1b[A\x1b[<0;5;5M\t\x1b'), [
            ('text', 'ab'), ('key', 'c-j'), ('key', 'backspace'), ('text', 'c'), ('key', 'c-j')])
        for key in (b'\x1b', b'\x1b\x1b', b'\x04', b'\x10', b''):
            self.assertEqual(self.ahead(key), [], key)

    def test_a_key_or_a_paste_in_two_parts(self):
        self.assertEqual(self.ahead(b'a\x1b', b'[Ab'), [('text', 'a'), ('text', 'b')])
        self.assertEqual(self.ahead(b'\x1b[200~x\r', b'y\x1b[201~'), [('paste', 'x\ny')])

    def test_what_a_terminal_answered_is_not_typed(self):
        for answer in (b'\x1b]11;rgb:1e1e/1e1e/2e2e\x1b\\', b'\x1b]10;rgb:ff/ff/ff\x07',
                       b'\x1bP>|WezTerm 2024\x1b\\', b'\x1b_Gi=31;OK\x1b\\', b'\x1b[?62;4c',
                       b'\x1b[12;40R', b'\x1b[?0u', b'\x1b[99999999u', b'\x1b[M !!'):
            self.assertEqual(''.join(v for _, v in self.ahead(b'a' + answer + b'b')), 'ab', answer)
        self.assertEqual(self.ahead(b'\x1b]11;rgb:1e', b'1e/00/00\x07'), [])
        paste = b'\x1b]0;title\x07 in a paste'
        self.assertIn('in a paste', self.ahead(b'\x1b[200~' + paste + b'\x1b[201~')[0][1])

    def test_no_word_is_changed(self):
        self.assertEqual(self.ahead(b'\x1bhi'), [('text', 'h'), ('text', 'i')])
        for enter in b'\x1b\r', b'\x1b[13;2u', b'\x1b[13;5u':
            self.assertEqual(self.ahead(b'a' + enter + b'b'),
                             [('text', 'a'), ('key', 'c-j'), ('text', 'b')])
        self.assertEqual(self.ahead(b'wrong\x15ok'),
                         [('text', 'wrong'), ('key', 'c-u'), ('text', 'ok')])

    def found(self, before, *after, draft=None):
        """Typed before the window, and then before its thread was found"""
        from t3_demo import Demo
        tmp, (r, w) = tempfile.TemporaryDirectory(), os.pipe()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        app = t3_ui.App(Demo(), demo_id('claude'), mail=True)
        self.addCleanup(app.leave)
        app.cache_root, app.demo, app.link, app.size = tmp.name, True, True, (35, 120)
        if draft:
            kept = app.kept(app.want)
            kept.save(dict(draft=draft, at=2))
            kept.close()
        app.put_in = Mock()
        os.write(w, before)
        t3_ui.ahead(app, r)
        for key in after:
            app.key(*key)
        app.client.subscribe('shell', '', {})
        self.process(app)
        return app

    def test_its_enter_comes_later(self):
        for enter in 'enter', 'c-enter', 'tab':
            app = self.found(b'a password', ('key', enter))
            app.key('key', 'enter')
            app.put_in.assert_not_called()
            self.assertEqual(app.editor.text, 'a password' + '\n' * (enter != 'tab'))
            self.assertIn('only just come', app.notice)
        app = self.found(b'', ('text', 'seen'), ('key', 'enter'))
        app.put_in.assert_called_once_with('seen', False)

    def test_a_draft_that_was_left(self):
        self.assertEqual(self.found(b'ls', draft='my plan').editor.text, 'my plan\nls')
        self.assertEqual(self.found(b'', ('text', 'X'), draft='my plan').editor.text, 'myX plan')


if __name__ == '__main__':
    unittest.main()
