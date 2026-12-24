"""Undo, alt-d and whole characters in the composer: python3 -B tests/t3_undo.py"""
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'fleet'))
from t3_input import Editor, Keys  # noqa: E402

ACCENT, FAMILY, FLAGS = 'e\u0301', '👩\u200d👧', '🇬🇧🇫🇷'


def typed(e, text):
    for ch in text:
        e.insert(ch)


class Undo(unittest.TestCase):
    def test_every_name_the_terminal_gives_it(self):
        for data in (b'\x1f', b'\x1b[95;6u', b'\x1b[45;6u', b'\x1b[45;5u'):
            e = Editor('one')
            e.insert(' two')
            (event,) = Keys().feed(data)
            self.assertTrue(e.key(event[1]))
            self.assertEqual((e.text, e.at), ('one', 3), data)

    def test_typing_goes_in_steps_that_start_at_a_word(self):
        e = Editor()
        typed(e, 'the first twenty letters and then a second lot of them')
        seen = []
        while e.undo():
            seen.append(e.text)
        self.assertEqual(seen, ['the first twenty letters and then a second lot ',
                                'the first twenty letters ', ''])

    def test_a_pause_a_move_and_a_paste_each_start_another(self):
        e = Editor()
        with patch('t3_input.time.monotonic', side_effect=[0, 0.1, 5, 5.1]):
            typed(e, 'abcd')
        e.undo()
        self.assertEqual(e.text, 'ab')
        e.key('left')
        typed(e, 'X')
        e.undo()
        self.assertEqual((e.text, e.at), ('ab', 1))
        typed(e, 'c')
        self.assertTrue(e.take('paste', 'p', None))
        typed(e, 'd')
        for want in ('acpb', 'acb', 'ab'):
            e.undo()
            self.assertEqual(e.text, want)

    def test_correcting_a_letter_stays_in_the_step(self):
        e = Editor()
        typed(e, 'teh')
        e.key('backspace')
        e.key('backspace')
        typed(e, 'he')
        e.undo()
        self.assertEqual(e.text, '')

    def test_each_command_is_one_and_nothing_left_is_harmless(self):
        e = Editor('one two\nthree four')
        for name in ('c-w', 'c-u', 'backspace', 'c-w', 'c-y', 'm-d'):
            e.key(name)
        while e.undo():
            pass
        self.assertEqual((e.text, e.at), ('one two\nthree four', 18))
        self.assertTrue(e.key('c-_'))

    def test_another_text_is_not_undone(self):
        e = Editor('sent')
        e.insert('!')
        e.set('')
        self.assertFalse(e.undo())
        self.assertEqual(e.text, '')

    def test_any_editing_comes_back_whole(self):
        rng = random.Random(1)
        keys = ['backspace', 'delete', 'left', 'right', 'c-w', 'c-u', 'c-k', 'c-y', 'm-d', 'home',
                'end', 'm-b', 'm-f']
        for _ in range(300):
            start = ''.join(rng.choice(['a', 'b ', '\n', '日', ACCENT, FAMILY]) for _ in range(12))
            e = Editor(start, rng.randrange(len(start)))
            for _ in range(40):
                if rng.random() < .4:
                    e.insert(rng.choice(['x', ' ', '\n', '日本', 'a long paste of text, more than 20']))
                else:
                    e.key(rng.choice(keys))
                self.assertTrue(0 <= e.at <= len(e.text))
            while e.undo():
                pass
            self.assertEqual(e.text, start)


class Characters(unittest.TestCase):
    def test_alt_d(self):
        e = Editor('foo.bar baz', 0)
        e.key('m-d')
        self.assertEqual((e.text, e.killed), ('.bar baz', 'foo'))
        e.key('m-d')
        self.assertEqual(e.text, ' baz')
        e.key('c-y')
        self.assertEqual(e.text, '.bar baz')
        e.key('end')
        e.key('m-d')
        self.assertEqual(e.text, '.bar baz')

    def test_what_looks_like_one_character_is_one(self):
        for one in (ACCENT, FAMILY, '👍🏽', '🇬🇧', '❤\ufe0f', '日'):
            e = Editor('a' + one + 'b')
            e.key('left')
            e.key('left')
            self.assertEqual(e.at, 1, one)
            e.key('right')
            self.assertEqual(e.at, 1 + len(one), one)
            e.key('backspace')
            self.assertEqual(e.text, 'ab', one)
        e = Editor(FLAGS)
        e.key('backspace')
        self.assertEqual(e.text, '🇬🇧')

    def test_tabs_wrap_and_move_as_wide_as_they_are_drawn(self):
        e = Editor()
        e.insert('\tab\tcd\n123456789')
        self.assertEqual(e.text, '\tab\tcd\n123456789')
        self.assertEqual([e.text[a:b] for a, b in e.layout(8)],
                         ['\tab', '\tcd', '12345678', '9'])
        e.at = 11
        self.assertTrue(e.vertical(-1, 20))
        self.assertEqual(e.at, 1)

    def test_up_and_down_stop_beside_a_joined_character(self):
        e = Editor('a' + FAMILY + 'b\nabcd')
        for at in range(len(FAMILY) + 4, len(e.text)):
            e.at, e.column = at, None
            e.vertical(-1, 20)
            self.assertFalse(1 < e.at < 1 + len(FAMILY), at)


if __name__ == '__main__':
    unittest.main()
