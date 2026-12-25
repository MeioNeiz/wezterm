"""The composer's vim mode: python3 -B tests/t3_vim.py. Against the real vim: t3_vim_real.py"""
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'fleet'))
import t3_images  # noqa: E402
import t3_ui  # noqa: E402
import t3_vim  # noqa: E402
from t3_demo import Demo, demo_id  # noqa: E402
from t3_input import Editor  # noqa: E402
from t3_view import ANSI, opening, width  # noqa: E402
from t3_vim import Vim  # noqa: E402

# Never the clipboard of whoever runs this
t3_images.WINDOWS = Path(os.devnull)/'none'
t3_images.ON_MAC = False
FAMILY = '👩\u200d👧'


def press(key, keys):
    for part in re.findall(r'<[\w[-]+>|.', keys, re.S):
        key(*(('key', part[1:-1]) if part[1:] else ('text', part)))


class Alone:
    """The editor with a UI that only writes down what vim asks of it"""

    def __init__(self, text='', at=0, remaps=None):
        Vim.register = '', False
        self.e, self.asked = Vim(text, at, remaps), []

    def key(self, kind, value):
        if self.e.take(kind, value, self.key):
            return
        if kind == 'text':
            self.e.insert(value)
        elif value == 'enter':
            self.asked.append(value)
        elif not self.e.key(value):
            self.asked.append(value)

    def __call__(self, keys):
        press(self.key, keys)
        return self.e.text, self.e.at


class Commands(unittest.TestCase):
    def check(self, text, at, keys, want, where=None):
        a = Alone(text, at)
        got = a('<esc>' + keys)
        self.assertEqual(got[0], want, (text, keys))
        if where is not None:
            self.assertEqual(got[1], where, (text, keys))
        return a

    def test_every_documented_command(self):
        # Escape first moves the cursor one left, as in vim
        for text, at, keys, want in [
                ('ab', 2, 'iX', 'aXb'), ('  ab', 4, 'IX', '  Xab'), ('ab', 1, 'aX', 'aXb'),
                ('ab', 0, 'AX', 'abX'), ('a\nb', 0, 'oX', 'a\nX\nb'), ('a\nb', 3, 'OX', 'a\nX\nb'),
                ('abcd', 0, 'lx', 'acd'), ('abcd', 4, 'hx', 'abd'), ('ab\ncd', 0, 'jx', 'ab\nd'),
                ('ab\ncd', 5, 'kx', 'a\ncd'), ('abc', 0, ' x', 'ac'), ('ab cd', 0, 'wx', 'ab d'),
                ('ab cd', 0, 'ex', 'a cd'), ('ab cd', 5, 'bx', 'ab d'), (' ab', 3, '0x', 'ab'),
                ('ab', 0, '$x', 'a'), (' ab', 0, '^x', ' b'), ('ab\ncd', 5, 'ggx', 'b\ncd'),
                ('ab\ncd', 0, 'Gx', 'ab\nd'), ('abcb', 0, 'fbx', 'acb'), ('abcb', 4, 'Fbx', 'acb'),
                ('abcb', 0, 'tcx', 'acb'), ('abcb', 4, 'Tax', 'acb'),
                ('abcbd', 0, 'fb;x', 'abcd'), ('abcbd', 0, 'fb;,x', 'acbd'),
                ('a(b)c', 0, '%x', 'a(bc'), ('ab', 0, 'rX', 'Xb'), ('a\nb\nc', 2, 'dd', 'a\nc'),
                ('ab cd', 0, 'lD', 'a'), ('ab cd', 0, 'dw', 'cd'), ('ab cd', 0, 'de', ' cd'),
                ('ab cd', 5, 'db', 'ab d'), ('abcd', 0, 'dfc', 'd'), ('abcd', 0, 'dtc', 'cd'),
                ('a\nb\nc', 0, 'dj', 'c'), ('a\nb\nc', 4, 'dk', 'a'), ('a\nb\nc', 4, 'dgg', ''),
                ('a\nb\nc', 0, 'jdG', 'a'), ('abc', 3, 'd0', 'c'), ('(a)b', 0, 'd%', 'b'),
                ('a\nb', 0, 'ccX', 'X\nb'), ('abc', 0, 'lCX', 'aX'), ('ab cd', 0, 'cwX', 'X cd'),
                ('ab', 0, 'sX', 'Xb'), ('ab\nc', 0, 'SX', 'X\nc'), ('ab', 0, 'yyp', 'ab\nab'),
                ('ab', 0, 'Yp', 'ab\nab'), ('ab cd', 0, 'ywP', 'ab ab cd'),
                ('a', 0, '>>', '  a'), ('    a', 0, '<lt><lt>', '  a'), ('a\n  b', 0, 'J', 'a b'),
                ('abc', 0, 'xu', 'abc'), ('abc', 0, 'x.', 'c'), ('ab cd', 0, 'diw', ' cd'),
                ('ab cd', 0, 'daw', 'cd'), ('a.b c', 0, 'diW', ' c'), ('a.b c', 0, 'daW', 'c'),
                ('a "b" c', 4, 'di"', 'a "" c'), ('a "b" c', 4, 'da"', 'a c'),
                ("a 'b' c", 4, "ci'X", "a 'X' c"), ('f(a, b)', 4, 'di(', 'f()'),
                ('f(a)', 3, 'da(', 'f'), ('f[a]', 3, 'di[', 'f[]'), ('f{a}', 3, 'da{', 'f'),
                ('abcd', 0, 'vld', 'cd'), ('abcd', 0, 'vlx', 'cd'), ('ab', 0, 'vy$p', 'aba'),
                ('abcd', 0, 'vlcX', 'Xcd'), ('abcd', 0, 'vlsX', 'Xcd'), ('abc', 0, 'ylwvp', 'aba'),
                ('abc', 0, 'vlrX', 'XXc'), ('aBc', 0, 'v$~', 'AbC'), ('ABC', 0, 'v$u', 'abc'),
                ('abc', 0, 'v$U', 'ABC'), ('a\nb', 0, 'Vj>', '  a\n  b'), ('  a', 0, 'V<lt>', 'a'),
                ('a\nb\nc', 0, 'VjJ', 'a b\nc'), ('abcd', 0, 'lvlohd', 'd'), ('ab cd', 0, 'viwd', ' cd'),
                ('ab\nc', 0, 'vVd', 'c'), ('ab', 0, 'vvx', 'b')]:
            with self.subTest(keys=keys):
                a = Alone(text, at)
                a('<esc>')
                a(keys.replace('<lt>', '\x01').replace('\x01', '<'))
                self.assertEqual(a.e.text, want)

    def test_counts(self):
        text = 'a b c d e f g h'
        for keys, want in (('2dw', 'c d e f g h'), ('d3w', 'd e f g h'), ('2d2w', 'e f g h'),
                           ('3x', ' c d e f g h'), ('3rX', 'XXX c d e f g h'),
                           ('dw3.', 'e f g h'), ('2f x', 'a bc d e f g h')):
            self.check(text, 0, keys, want)
        self.check('a', 0, '3ib<esc>', 'bbba', 2)
        self.check('a', 0, '2ob<esc>', 'a\nb\nb')
        started = time.perf_counter()
        a = Alone('word ' * 200)
        a('<esc>' + '9' * 40 + 'wx')
        a('99999999>>99999999p99999999J')
        self.assertLess(time.perf_counter() - started, 1)

    def test_dot(self):
        self.check('one two three', 0, 'cwX<esc>w.w.', 'X X X')
        self.check('a\nb\nc', 0, 'A!<esc>j.j.', 'a!\nb!\nc!')
        self.check('one two', 0, 'ciwX<backspace>Y<esc>w.', 'Y Y')
        self.check('abcdef', 0, 'vld.', 'ef')
        self.check('a\nb\nc\nd', 0, 'Vjd.', '')
        self.check('ab cd', 0, 'cw<esc>.', 'cd')
        a = self.check('x', 0, 'A', 'x')
        a.key('text', ' fast')
        a.key('paste', ' and\npasted')
        a('<esc>.')
        self.assertEqual(a.e.text, 'x fast and\npasted fast and\npasted')

    def test_undo_steps(self):
        a = Alone('one two three')
        a('<esc>dwdwcwX Y<esc>')
        self.assertEqual(a.e.text, 'X Y')
        self.assertEqual([a('u')[0] for _ in range(4)],
                         ['three', 'two three', 'one two three', 'one two three'])
        a('dwdw2u')
        self.assertEqual(a.e.text, 'one two three')
        a('x3.<c-_>')
        self.assertEqual(a.e.text, 'ne two three')

    def test_paste_from_the_terminal(self):
        a = Alone('ab')
        a('<esc>$')
        a.key('paste', 'X\nY')
        self.assertEqual((a.e.text, a.e.at, a.e.mode), ('abX\nY', 4, 'NORMAL'))
        a('u')
        self.assertEqual(a.e.text, 'ab')
        a('0v')
        a.key('paste', 'Z')
        self.assertEqual((a.e.text, a.e.mode), ('Zb', 'NORMAL'))

    def test_wide_and_joined_characters_stay_whole(self):
        text = f'日本 e\u0301{FAMILY}x'
        for keys, want in (('x', text[1:]), ('3lx', '日本 ' + FAMILY + 'x'),
                           ('$hx', '日本 e\u0301x'), ('3lrZ', '日本 Z' + FAMILY + 'x'),
                           ('$i<backspace>', '日本 e\u0301x'), ('4lvd', '日本 e\u0301x')):
            self.check(text, 0, keys, want)
        self.check('日本日本\nabcdefgh', 0, 'lljx', '日本日本\nabcdfgh')
        self.check('abc日本', 0, 'dw', '日本')

    def test_tabs(self):
        self.check('\ta\n12345678', 0, 'lj', '\ta\n12345678', 7)
        self.check('\ta', 0, '>>', '\t  a')
        for text, want in (('\t  a', '\ta'), ('\t\ta', '\ta'), ('\t a', '\ta'), (' a', 'a')):
            self.check(text, 0, '<<', want)
        a = Alone('\ta')
        a('<esc>v$')
        self.assertEqual(ANSI.sub('', a.e.shown(0, 2)), '    a')

    def test_the_cursor_is_never_between_or_beyond(self):
        import random
        rng = random.Random(3)
        keys = list('hjklwebWEB0^$gGfFtT;,%dcyxrsSDCJ~oOpPuvViIaA.i"([2 3><') + ['<esc>', '<esc>',
                    '<left>', '<up>', '<backspace>', '<c-w>', '<c-k>', '<m-d>', '<delete>', '日',
                    FAMILY[0]]
        for _ in range(400):
            start = ''.join(rng.choice(['a', ' ', '\n', '日', 'e\u0301', FAMILY, '(', ')', '"'])
                            for _ in range(rng.randrange(14)))
            a = Alone(start)
            for _ in range(60):
                k = rng.choice(keys)
                a(k)
                e = a.e
                self.assertTrue(0 <= e.at <= len(e.text), (start, k))
                if e.mode == 'NORMAL' and e.at and e.text[e.at - 1] != '\n':
                    self.assertTrue(e.at < len(e.text) and e.text[e.at] != '\n', (start, k))
                e.shown(0, len(e.text))
            a('<esc><esc>')
            a.e.mode, a.asked = 'NORMAL', []
            while a.e.undo():
                pass
            self.assertEqual(a.e.text, start)


class Modes(unittest.TestCase):
    def test_escape(self):
        a = Alone('one', 3)
        a('<esc>')
        self.assertEqual((a.e.mode, a.e.at, a.asked), ('NORMAL', 2, []))
        a('2d<esc>')
        self.assertEqual((a.e.pending, a.asked), ('', []))
        a('v<esc>')
        self.assertEqual((a.e.mode, a.asked), ('NORMAL', []))
        a('<esc>')
        self.assertEqual(a.asked, ['esc'])
        a('i<c-[>')
        self.assertEqual((a.e.mode, a.asked), ('NORMAL', ['esc']))

    def test_escape_read_together_with_the_next_key(self):
        a = Alone('one two', 7)
        a('<m-b>')
        self.assertEqual((a.e.mode, a.e.at), ('NORMAL', 4))
        a('i')
        a('<m-0>x')
        self.assertEqual((a.e.mode, a.e.text), ('NORMAL', 'ne two'))

    def test_no_letter_after_an_escape_reaches_the_ui(self):
        # Alt-q sends a held queue, alt-c freezes
        for n in range(33, 127):
            if chr(n) in '<>':
                continue
            with self.subTest(chr(n)):
                a = Alone('a draft', 7)
                self.assertTrue(a.key('key', 'm-' + chr(n)) is not False)
                self.assertFalse([x for x in a.asked if str(x).startswith('m-')])

    def test_a_run_of_keys_read_together(self):
        a = Alone('one two')
        a('<esc>')
        a.key('text', 'dwihello there')
        self.assertEqual((a.e.text, a.e.mode), ('hello theretwo', 'INSERT'))

    def test_letters_do_nothing_else(self):
        a = Alone()
        a('<esc>')
        for ch in 'qzQZmn&*!@#+-_=:"\'\\':
            a(ch)
        self.assertEqual((a.e.text, a.asked), ('', []))

    def test_edges_search_and_help_go_to_the_ui(self):
        a = Alone('a\nb')
        a('<esc>jjk')
        self.assertEqual(a.asked, ['down'])
        a('k/?<up>')
        self.assertEqual(a.asked, ['down', 'up', 'c-r', '?', 'up'])
        a('dk')
        self.assertEqual((a.e.text, len(a.asked)), ('a\nb', 5))

    def test_an_arrow_drops_a_command_that_waits_for_a_letter(self):
        a = Alone('abc')
        a('<esc>r<right>x')
        self.assertEqual(a.e.text, 'bc')
        a('d<right>')
        self.assertEqual(a.e.text, 'c')

    def test_remaps(self):
        a = Alone(remaps={'jj': '<Esc>', 'abc': '<Esc>', 'kk': 'x'})
        a('ajj')
        self.assertEqual((a.e.text, a.e.mode), ('a', 'NORMAL'))
        a('akkj')
        with patch('t3_vim.time.monotonic', return_value=time.monotonic() + 2):
            a('j')
        self.assertEqual((a.e.text, a.e.mode), ('akkjj', 'INSERT'))
        a.key('text', 'xjj0')
        self.assertEqual((a.e.text, a.e.mode, a.e.at), ('akkjjx', 'NORMAL', 0))

    def test_only_from_the_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'settings.json'
            with patch.object(t3_vim, 'SETTINGS', path):
                for text, want in ((None, Editor), ('{', Editor), ('[]', Editor), ('{}', Editor),
                                   ('{"editorMode": "normal"}', Editor),
                                   ('{"editorMode": "vim", "vimInsertModeRemaps": 3}', Vim)):
                    if text is not None:
                        path.write_text(text)
                    self.assertIs(type(t3_vim.editor('x', 0)), want, text)

    def test_typing_time(self):
        for mode in ('insert', 'normal'):
            a = Alone('word ' * 4000)
            a('<esc>' if mode == 'normal' else '')
            times = []
            for i in range(400):
                started = time.perf_counter()
                a.key('text', 'a' if mode == 'insert' else 'wblhx~'[i % 6])
                times.append(time.perf_counter() - started)
            self.assertLess(sorted(times)[380], .001, mode)


class InTheUi(unittest.TestCase):
    def app(self, tid='claude'):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = Path(tmp.name)/'settings.json'
        settings.write_text(json.dumps(dict(editorMode='vim')))
        patcher = patch.object(t3_vim, 'SETTINGS', settings)
        patcher.start()
        self.addCleanup(patcher.stop)
        app = t3_ui.App(Demo(), demo_id(tid), mail=True)
        app.cache_root = tmp.name
        app.demo = app.link = True
        app.size = (35, 120)
        app.guard = lambda *a: lambda: None
        self.addCleanup(os.close, app.wake_r)
        self.addCleanup(app.leave)
        app.client.subscribe('shell', '', {})
        while not app.events.empty():
            _, name, event = app.events.get()
            app.on_t3(name, event)
        self.stopped = []
        app.interrupt = lambda: self.stopped.append(1)
        app.editor.set('')
        return app

    def rows(self, app):
        return [ANSI.sub('', row) for row in app.frame(35, 120)]

    def test_the_first_escape_does_not_stop_the_turn(self):
        app = self.app()
        with patch.object(type(app.thread), 'active', return_value=True):
            press(app.key, 'words<esc>')
            self.assertEqual((self.stopped, app.editor.text, app.editor.mode),
                             ([], 'words', 'NORMAL'))
            press(app.key, 'd<esc>')
            self.assertEqual(self.stopped, [])
            press(app.key, '<esc>')
            self.assertEqual(self.stopped, [1])

    def test_words_typed_at_a_question_are_text(self):
        for before, keys, after in (
                ('line one\nline two<esc>', 'add dd it', 'line one\nline twoadd dd it'),
                ('keep this<esc>', '2 dd files', 'keep this2 dd files'),
                ('<esc>', 'hello there', 'hello there'), ('two words<esc>d', 'dd', 'two wordsdd'),
                ('two words<esc>vb', 'x', 'two wordsx'), ('two words', 'add', 'two wordsadd')):
            for sent in (False, True):
                app = self.app()
                app.ask = lambda: ({'id': 'q'}, {}, [dict(id='q', question='Which?', options=[
                    dict(label=x) for x in ('Red', 'Blue')])])
                press(app.key, before)
                app.enter_focus()
                app.focus['sent'] = sent
                for ch in keys:
                    app.key('text', ch)
                self.assertEqual((app.editor.text, app.editor.mode), (after, 'INSERT'),
                                 (before, sent))
        app.forms.clear()
        app.focus = None
        app.editor.set('draft')
        press(app.key, '<esc>')
        app.enter_focus()
        app.key('paste', 'dd\ntwo')
        self.assertEqual(app.editor.text, 'draftdd\ntwo')
        press(app.key, '<esc>u')
        self.assertEqual(app.editor.text, 'draft')

    def test_no_letter_answers_a_question(self):
        import string
        app = self.app()
        answered = []
        app.answer = lambda *a: answered.append(a)
        ask = ('q', 'Allow?', [dict(id=None, question='Allow?', options=[
            dict(label=x) for x in ('Allow once', 'Always', 'Decline')])])
        app.ask = lambda: ask
        press(app.key, '<esc>')
        for ch in string.printable.strip():
            app.key('text', ch)
            self.assertIsNone(app.focus, ch)
            app.help = False
            if app.editor.mode != 'NORMAL' or app.editor.pending:
                press(app.key, '<esc>')
            app.editor.set('')
        self.assertEqual(answered, [])

    def test_history_with_j_and_k_keeps_the_draft(self):
        app = self.app()
        app.sent = lambda: ['first', 'second\nof two']
        press(app.key, 'my draft<esc>k')
        self.assertEqual((app.editor.text, app.editor.at), ('second\nof two', 12))
        press(app.key, 'kk')
        self.assertEqual(app.editor.text, 'first')
        press(app.key, 'jjj')
        self.assertEqual((app.editor.text, app.editor.mode), ('my draft', 'NORMAL'))
        press(app.key, 'k<esc>')
        self.assertEqual(app.editor.text, 'my draft')

    def test_wrapped_rows_come_before_history(self):
        app = self.app()
        app.sent = lambda: ['first']
        app.size = (35, 60)
        text = 'word ' * 30
        app.editor.set(text)
        press(app.key, '<esc>k')
        self.assertEqual(app.editor.text, text)
        press(app.key, 'kkk')
        self.assertEqual(app.editor.text, 'first')

    def test_the_title_stands_beside_the_mode(self):
        app = self.app()
        title = app.thread.thread['title']
        self.assertTrue(self.rows(app)[-1].startswith(f' -- INSERT -- {title} '), self.rows(app)[-1])
        for w in range(20, 160, 7):
            self.assertLessEqual(width(ANSI.sub('', app.footer(w))), w)
        app.say('a warning ' * 10)
        shown = ANSI.sub('', app.footer(120))
        self.assertIn('a warning a warning', shown)
        self.assertNotIn(title, shown)

    def test_what_the_agent_said_last_follows_the_title(self):
        app = self.app()
        for w in range(20, 260, 7):
            self.assertLessEqual(width(ANSI.sub('', app.footer(w))), w)
        self.assertIn(' · Fixed both hands. The search keeps the better roll',
                      ANSI.sub('', app.footer(200)))
        self.assertIn('enter sends', ANSI.sub('', app.footer(110)))
        self.assertNotIn('Fixed both', ANSI.sub('', app.footer(60)))
        app.stash = 'kept'
        self.assertTrue(ANSI.sub('', app.footer(110)).endswith(
            '…  text put aside · ctrl-s brings it back'))

    def test_the_start_of_a_message_as_plain_words(self):
        for text, said in (
                ('', ''), ('Done.', 'Done.'),
                ('**It works.** See [the note](/a/b.md) and `x.py` for more. Then this.',
                 'It works. See the note and x.py for more.'),
                ('```sh\nrm x\n```\nThe first three checks passed: all of them.\n\n- one',
                 'The first three checks passed'),
                ('## What changed\n\n- the snake_case name is kept as it was',
                 'What changed the snake_case name is kept as it was'),
                ('```\nnever ended', '')):
            with self.subTest(text=text):
                self.assertEqual(opening(text), said)

    def test_the_mode_and_the_selection_show(self):
        app = self.app()
        app.editor.set('one two')
        self.assertIn('-- INSERT --', self.rows(app)[-1])
        press(app.key, '<esc>2d')
        self.assertIn('-- NORMAL -- 2d', self.rows(app)[-1])
        press(app.key, '<esc>viw')
        self.assertIn('-- VISUAL --', self.rows(app)[-1])
        self.assertIn('one \x1b[7mtwo\x1b[27m', ''.join(app.frame(35, 120)))
        press(app.key, '<esc>?')
        self.assertTrue(app.help)

    def test_esc_closes_a_list_and_leaves_insert(self):
        app = self.app()
        press(app.key, '/mod')
        self.assertIn('/model', '\n'.join(self.rows(app)))
        press(app.key, '<esc>')
        self.assertIn('-- NORMAL --', self.rows(app)[-1])
        self.assertNotIn('/model', '\n'.join(self.rows(app)))
        press(app.key, '0x')
        self.assertEqual(app.editor.text, 'mod')

    def test_the_box_of_a_new_thread(self):
        app = self.app()
        app.open_panel('new')
        self.assertIn('-- INSERT --', self.rows(app)[-1])
        press(app.key, 'fix teh gear<esc>bbcwthe<esc>')
        text = app.panel['text']
        self.assertEqual(text.text, 'fix the gear')
        self.assertIn('-- NORMAL --', self.rows(app)[-1])
        press(app.key, 'viw')
        self.assertIn('\x1b[7mthe\x1b[27m', ''.join(app.frame(35, 120)))
        press(app.key, '<esc>jk?/')
        app.key('paste', '\n\tX')
        self.assertEqual((text.text, self.stopped), ('fix the\n\tX gear', []))
        press(app.key, 'u<tab>')
        self.assertNotIn('--', self.rows(app)[-1])
        press(app.key, 'x<esc>')
        self.assertEqual((app.panel['field'], text.text), (None, 'fix the gear'))
        press(app.key, 'd<esc>')
        self.assertTrue(app.panel)
        press(app.key, '<esc>')
        self.assertEqual((app.panel, app.unsent), (None, 'fix the gear'))

    def test_a_new_thread_starts_from_normal(self):
        app = self.app()
        app.open_panel('new')
        begun = []
        app.begin = lambda launch, kept=None, text='': begun.append(text)
        press(app.key, 'words<esc><enter>')
        self.assertEqual((begun, app.panel), (['words'], None))

    def test_sending_goes_back_to_insert(self):
        app = self.app()
        sent = []
        app.submit = lambda later=False: (sent.append(app.editor.text), app.editor.set(''))
        press(app.key, 'hello<esc><enter>next')
        self.assertEqual((sent, app.editor.text), (['hello'], 'next'))

    def test_queueing_with_tab_from_either_mode(self):
        for keys in ('hello<tab>', 'hello<esc><tab>', 'hello<esc>v<tab>'):
            app = self.app()
            app.thread.runs['run'].update(status='running')
            press(app.key, keys + 'next')
            self.assertEqual(([(m['text'], m['now']) for m in app.sending], app.editor.text),
                             ([('hello', False)], 'next'), keys)


if __name__ == '__main__':
    unittest.main()
