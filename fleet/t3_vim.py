"""Vim keys for the composer, as Claude Code has them (code.claude.com, interactive-mode).
Positions are indexes into the text; the one of a line break stands for the end of its line"""
import json
import re
import time
import unicodedata
from pathlib import Path

from t3_input import Editor, after, before, drawn
from t3_paste import FOLD
from t3_view import cell, width

SETTINGS = Path.home()/'.claude/settings.json'
ESC = ('esc', 'c-[')
# The UI's own keys that send or put away the text: what is typed next is a new message
DONE = ('enter', 'c-enter', 'c-s', 'c-c')
AS = {'left': 'h', 'right': 'l', 'up': 'k', 'down': 'j', 'home': '0', 'end': '$',
      'delete': 'x', 'backspace': '\b'}
SHORT = {'x': 'dl', 'X': 'dh', 'D': 'd$', 'C': 'c$', 's': 'cl', 'S': 'cc', 'Y': 'yy'}
COMMAND = re.compile(r'([1-9]\d*)?(?:([dcy<>])([1-9]\d*)?)?(.*)', re.S)
PAIRS = {'(': '()', ')': '()', 'b': '()', '[': '[]', ']': '[]', '{': '{}', '}': '{}', 'B': '{}'}
INDENT, MOST = 2, 9999


def editor(text='', at=None):
    """The box of a message: only there are long pastes folded"""
    try:
        settings = json.loads(SETTINGS.read_text())
        if settings.get('editorMode') == 'vim':
            return Vim(text, at, settings.get('vimInsertModeRemaps'), folds=True)
    except (OSError, ValueError, AttributeError):
        pass
    return Editor(text, at, folds=True)


def kind(ch, big=False):
    """0 for a blank, else a number that a word's characters share"""
    if ch.isspace():
        return 0
    if FOLD.match(ch):
        return 8
    if big:
        return 1
    if ch.isascii():
        return 2 if ch.isalnum() or ch == '_' else 1
    if '\u3040' <= ch <= '\u309f':
        return 3
    if '\u30a0' <= ch <= '\u30ff':
        return 4
    if '\uac00' <= ch <= '\ud7a3':
        return 5
    if '\u4e00' <= ch <= '\u9fff' or '\u3400' <= ch <= '\u4dbf' or ch >= '\U00020000':
        return 6
    if ch.isalnum() or unicodedata.category(ch)[0] == 'M':
        return 2
    return 7 if cell(ch) == 2 else 1


class Vim(Editor):
    # One for every thread, so a yank in one can be put in another: text, whole lines
    register = '', False

    def __init__(self, text='', at=None, remaps=None, folds=False):
        self.mode, self.pending, self.anchor = 'INSERT', '', 0
        self.goal, self.found = None, None
        # The last change as (count, keys, what was typed), and the one being typed
        self.last, self.typing, self.replaying = None, None, False
        self.remaps = {k for k, v in remaps.items() if len(k) == 2 and v == '<Esc>'} \
            if isinstance(remaps, dict) else set()
        self.before = '', 0
        super().__init__(text, at, folds)

    # what the UI calls

    @property
    def status(self):
        return f'-- {self.mode} --' + (' ' + self.pending if self.pending.strip() else '')

    def set(self, text, at=None):
        super().set(text, at)
        self.pending, self.typing, self.goal = '', None, None
        if self.mode != 'INSERT':
            self.mode = 'NORMAL'
            self._clamp()

    def to_end(self):
        """For words typed at something else: they are text, whatever the mode was"""
        if self.mode != 'INSERT':
            self._normal()
            self._start(1, 'A')
        super().to_end()

    def shown(self, a, b):
        plain = super().shown
        if self.mode[0] != 'V':
            return plain(a, b)
        start, end = self._selection()
        i, j = max(a, start), min(b, end)
        if i < j:
            return f'{plain(a, i)}\x1b[7m{plain(i, j)}\x1b[27m{plain(j, b)}'
        blank = a == b and start <= a < max(end, start + 1)
        return '\x1b[7m \x1b[27m' if blank else plain(a, b)

    def take(self, kind, value, again):
        """True when the key was one of vim's. again is the UI's key(), for what a command
        asks of it: up and down at an edge, and a run of keys read together"""
        if self.mode == 'INSERT':
            return self._insert(kind, value, again)
        if kind == 'paste':
            self._paste(value)
            return True
        if kind == 'text':
            if len(value) == 1:
                self._press(value, again)
            else:
                for i, ch in enumerate(value):
                    if self.mode == 'INSERT':
                        again('text', value[i:])
                        break
                    again('text', ch)
            return True
        if kind != 'key':
            return False
        if value in ESC:
            if self.pending:
                self.pending = ''
            elif self.mode != 'NORMAL':
                self._normal()
            else:
                # The UI's own: back from history, else stop the turn
                if value != 'esc':
                    again('key', 'esc')
                return value != 'esc'
            return True
        if self.pending[-1:] == 'r' and value == 'enter':
            self._press('\n', again)
            return True
        waiting = self._waiting()
        if value in AS and not waiting:
            if value in ('up', 'down') and self.mode == 'NORMAL' and not self.pending:
                return False
            self._press(AS[value], again)
            return True
        self.pending = ''
        if waiting and value in AS:
            return True
        if value in DONE and self.raw:
            self._normal()
            self.mode = 'INSERT'
        return False

    def insert(self, text):
        if self.typing and not self.replaying and text:
            self.typing[2].append((Editor.insert, text))
        super().insert(text)
        if self.mode[0] == 'V':
            self.mode = 'NORMAL'

    def swap(self, old, new):
        super().swap(old, new)
        if self.mode[0] == 'V':
            self.mode = 'NORMAL'
        self._clamp()

    def become(self, text):
        super().become(text)
        self.pending, self.typing, self.goal = '', None, None
        if self.mode[0] == 'V':
            self.mode = 'NORMAL'
        self._clamp()

    def key(self, name):
        text = self.raw
        if self.typing and not self.replaying and name not in ('c-_', 'c--'):
            self.typing[2].append((Editor.key, name))
        done = super().key(name)
        if self.mode == 'INSERT':
            if done and self.raw == text and self.typing:
                # As in vim, only what comes after the move is repeated
                self.typing = [1, 'i', []]
        else:
            if self.raw != text and self.mode[0] == 'V':
                self.mode = 'NORMAL'
            self.goal = None
            self._clamp()
        return done

    def vertical(self, step, limit):
        done = super().vertical(step, limit)
        if self.mode != 'INSERT':
            self.goal = None
            self._clamp()
        elif done and self.typing:
            self.typing = [1, 'i', []]
        return done

    def click(self, at):
        super().click(at)
        self.pending, self.goal = '', None
        if self.mode != 'INSERT':
            self._normal()
        elif self.typing:
            self.typing = [1, 'i', []]

    # modes

    def _insert(self, kind, value, again):
        if kind == 'text':
            if self.remaps:
                return self._remapped(value, again)
            return False
        if kind == 'key':
            if value in ESC:
                self._leave()
                return True
            # An escape and a letter read together look like alt and the letter. Alt-q would send
            # a held queue, so it is always vim's here: alt keys are for NORMAL
            if value[:2] == 'm-' and len(value) == 3:
                self._leave()
                again('text', value[2:])
                return True
        if kind == 'paste':
            return super().take(kind, value, again)
        return False

    def _remapped(self, value, again):
        was, when = self.before
        self.before = value[-1], time.monotonic()
        if len(value) == 1:
            if was + value in self.remaps and self.raw[self.at - 1:self.at] == was and \
                    time.monotonic() - when < 1:
                self.key('backspace')
                self._leave()
                return True
            return False
        at = min((i for i in (value.find(k) for k in self.remaps) if i >= 0), default=-1)
        if at < 0:
            return False
        self.insert(value[:at])
        self._leave()
        if value[at + 2:]:
            again('text', value[at + 2:])
        return True

    def _start(self, count, keys, at=None):
        """INSERT, keeping what is typed for the dot"""
        if at is not None:
            self.at = at
        self.mode = 'INSERT'
        if not self.replaying:
            self.typing = [count, keys, []]
        # What is typed next belongs to the command's own undo step
        self.run = (0, self.at, time.monotonic()) if self.held is not None and \
            len(self.steps) > self.held else None

    def _leave(self):
        if self.typing:
            count, keys, typed = self.typing
            self.last, self.typing = (count, keys, typed), None
            if keys in ('i', 'I', 'a', 'A', 'o', 'O') and count > 1 and (typed or keys in 'oO'):
                # In the step of what was typed
                self.held = max(len(self.steps) - 1, 0)
                self._typed(count - 1, keys, typed)
                self.held = None
        if self.at > self._sol():
            self.at = before(self.raw, self.at)
        self._normal()

    def _typed(self, times, keys, typed):
        for _ in range(min(times, MOST)):
            if keys in ('o', 'O'):
                self.at = self._eol()
                self._splice(self.at, self.at, '\n')
            for call, value in typed:
                call(self, value)

    def _normal(self):
        self.mode, self.pending, self.run, self.goal = 'NORMAL', '', None, None
        self.before = '', 0
        self._clamp()

    # one undo step for a command, however many splices it takes

    held = None

    def _begin(self):
        self.run, self.held = None, len(self.steps[-self.UNDOS + 1:])
        self.steps = self.steps[-self.UNDOS + 1:]

    def _splice(self, a, b, text, typed=False):
        if self.held is not None and len(self.steps) > self.held:
            if a != b or text:
                self.steps[-1].append((a, self.raw[a:b], len(text), self.at))
                self.raw = self.raw[:a] + text + self.raw[b:]
                self.at = a + len(text)
            return
        super()._splice(a, b, text, typed)

    # places

    def _sol(self, i=None):
        return self.raw.rfind('\n', 0, self.at if i is None else i) + 1

    def _eol(self, i=None):
        end = self.raw.find('\n', self.at if i is None else i)
        return len(self.raw) if end < 0 else end

    def _first(self, i):
        """The first character of its line that is no blank, or the last one"""
        a, b = self._sol(i), self._eol(i)
        at = a
        while at < b and self.raw[at].isspace():
            at += 1
        return at if at < b or a == b else before(self.raw, b)

    def _clamp(self):
        """The cursor is on a character, unless its line has none"""
        if self.mode == 'INSERT' or self.mode[0] == 'V':
            return
        a, b = self._sol(), self._eol()
        if self.at >= b > a:
            self.at = before(self.raw, b)
        elif 0 < self.at < len(self.raw) and self.at > a:
            self.at = before(self.raw, after(self.raw, self.at))

    def _kind(self, i, big):
        return kind(self.raw[i], big) if i < len(self.raw) else 0

    def _empty(self, i):
        return (i == 0 or self.raw[i - 1] == '\n') and self._eol(i) == i

    def _run(self, i, big, step):
        """Past the characters of the same kind, within the line's own positions"""
        t, k = self.raw, self._kind(i, big)
        if step > 0:
            while i < len(t) and self._kind(i, big) == k:
                i = after(t, i)
        else:
            while i >= 0 and self._kind(i, big) == k:
                i = before(t, i) if i else -1
        return i

    def _word_on(self, i, count, big, stops):
        """w. With an operator the last word stops at the end of its line"""
        t, n = self.raw, len(self.raw)
        for left in range(count - 1, -1, -1):
            if i >= n:
                break
            ends, k = stops and not left, self._kind(i, big)
            i = after(t, i)
            if ends and (i >= n or t[i] == '\n' or t[i - 1] == '\n'):
                return i
            if k:
                while i < n and self._kind(i, big) == k:
                    i = after(t, i)
                if ends and (i >= n or t[i] == '\n'):
                    return i
            while i < n and not self._kind(i, big) and not self._empty(i):
                if ends and t[i] == '\n':
                    return i
                i = after(t, i)
        return i

    def _word_end(self, i, count, big, stop=False):
        """e, onto the last character. stop is for cw, which stays in a word it ends"""
        t, n = self.raw, len(self.raw)
        last = before(t, n) if n and t[-1] != '\n' else n
        for _ in range(count):
            k, i = self._kind(i, big), after(t, i)
            if i >= n:
                return last
            if k and self._kind(i, big) == k:
                i = self._run(i, big, 1)
            elif not stop or not k:
                while i < n and not self._kind(i, big):
                    i = after(t, i)
                if i >= n:
                    return last
                i = self._run(i, big, 1)
            i, stop = before(t, i), False
        return i

    def _word_back(self, i, count, big, op):
        for _ in range(count):
            if not i:
                # Only an empty first line is left with a word still to go
                return None if op and self._empty(0) else 0
            i = before(self.raw, i)
            while i and not self._kind(i, big) and not self._empty(i):
                i = before(self.raw, i)
            if self._kind(i, big):
                i = self._run(i, big, -1)
                i = after(self.raw, i) if i >= 0 else 0
        return i

    def _find(self, how, ch, count, again=False):
        """f F t T in the line, or None"""
        t, i, a, b = self.raw, self.at, self._sol(), self._eol()
        step = 1 if how in 'ft' else -1
        if again and how in 'tT' and count == 1:
            near = after(t, i) if step > 0 else before(t, i)
            i = near if a <= near < b and t.startswith(ch, near) else i
        for _ in range(count):
            i = t.find(ch, after(t, i), b) if step > 0 else t.rfind(ch, a, i)
            if i < 0:
                return None
        return i if how in 'fF' else before(t, i) if step > 0 else after(t, i)

    def _bracket(self):
        """% from the cursor, or from the next bracket in the line"""
        t = self.raw
        found = re.compile(r'[()\[\]{}]').search(t, self.at, self._eol())
        if not found:
            return None
        i = found.start()
        pair = PAIRS[t[i]]
        step, depth = (1 if t[i] == pair[0] else -1), 0
        while 0 <= i < len(t):
            if t[i] in pair:
                depth += 1 if t[i] == pair[0] else -1
                if not depth:
                    return i
            i += step
        return None

    def _lines(self, i, count):
        """That many lines on, at the column the cursor came with"""
        t = self.raw
        if self.goal is None:
            self.goal = width(drawn(t[self._sol(i):i]))
        a = self._sol(i)
        for _ in range(abs(count)):
            if count > 0:
                b = self._eol(a)
                if b == len(t):
                    break
                a = b + 1
            elif a:
                a = self._sol(a - 1)
            else:
                break
        at, b, used = a, self._eol(a), 0
        while at < b:
            to = after(t, at)
            used += width(drawn(t[at:to]))
            if used > self.goal:
                break
            at = to
        return at

    def _motion(self, rest, n, op):
        """(where, how) for a motion, None when it cannot be made. how is ex for exclusive,
        in for inclusive, lines, or to, for a line's end: exclusive, and never adjusted"""
        t, i, count, key = self.raw, self.at, min(n or 1, MOST), rest[0]
        if key == 'h' or key == '\b' and op:
            a, start = self._sol(), i
            for _ in range(count):
                i = before(t, i) if i > a else a
            return (i, 'ex') if i < start else None
        if key == 'l' or key == ' ' and op:
            b = self._eol()
            for _ in range(count):
                i = after(t, i) if i < b else b
            return i, 'ex'
        if key in ' \b':
            # These two go on to the next line, and an empty line is a stop too
            for _ in range(count):
                if key == ' ':
                    j = after(t, i)
                    if j < len(t) and t[j] == '\n' and not self._empty(j) and t[i] != '\n':
                        j += 1
                    if j >= len(t) and not self._empty(len(t)):
                        break
                else:
                    j = before(t, i)
                    if i and t[j] == '\n' and not self._empty(j):
                        j = before(t, j)
                i = j
            return i, 'ex'
        if key in 'jk':
            a, b = self._sol(), self._eol()
            if b == len(t) if key == 'j' else not a:
                return None
            return self._lines(i, count if key == 'j' else -count), 'lines'
        if key in 'wW':
            return self._word_on(i, count, key == 'W', op), 'ex'
        if key in 'eE':
            return self._word_end(i, count, key == 'E'), 'in'
        if key in 'bB':
            to = self._word_back(i, count, key == 'B', op) if i else None
            return None if to is None else (to, 'ex')
        if key == '0':
            return self._sol(), 'ex'
        if key == '^':
            return self._first(i), 'ex'
        if key == '$':
            if count > 1 and self._eol() == len(t):
                return None
            for _ in range(count - 1):
                if self._eol(i) == len(t):
                    break
                i = self._eol(i) + 1
            if not op:
                self.goal = float('inf')
            return self._eol(i), 'to'
        if key in 'gG':
            if rest == 'gg' or n:
                i = 0
                for _ in range(count - 1):
                    if self._eol(i) == len(t):
                        break
                    i = self._eol(i) + 1
            else:
                i = len(t)
            return self._first(i), 'lines'
        if key in 'fFtT':
            self.found = key, rest[1]
            to = self._find(key, rest[1], count)
            return None if to is None else (to, 'in' if key in 'ft' else 'ex')
        if key in ';,' and self.found:
            how, ch = self.found
            how = how.swapcase() if key == ',' else how
            to = self._find(how, ch, count, True)
            return None if to is None else (to, 'in' if how in 'ft' else 'ex')
        if key == '%':
            to = self._bracket()
            return None if to is None else (to, 'in')
        return None

    # text objects, as (start, end)

    def _object(self, which, count):
        around, what = which[0] == 'a', which[1]
        if what in 'wW':
            return self._words(around, what == 'W', count)
        if what in '"\'`':
            return self._quotes(around, what)
        return self._brackets(around, PAIRS[what], count) if what in PAIRS else None

    def _words(self, around, big, count):
        t, sol, eol = self.raw, self._sol(), self._eol()

        def end(i):
            k = self._kind(i, big)
            while i < eol and self._kind(i, big) == k:
                i = after(t, i)
            return i
        a = b = self.at
        if sol == eol:
            return a, b
        k = self._kind(a, big)
        while a > sol and self._kind(before(t, a), big) == k:
            a = before(t, a)
        blank_first, trailing = not k, False
        for _ in range(count):
            if b >= eol:
                break
            if not around:
                b = end(b)
                continue
            first = self._kind(b, big)
            b = end(b)
            if blank_first or not first:
                b = end(b) if b < eol else b
            else:
                trailing = b < eol and not self._kind(b, big)
                b = end(b) if trailing else b
        if around and not blank_first and not trailing:
            i = a
            while i > sol and not self._kind(i - 1, big):
                i -= 1
            a = i if i > sol else a
        return a, b

    def _quotes(self, around, quote):
        t, sol, eol = self.raw, self._sol(), self._eol()
        places, i = [], sol
        while i < eol:
            if t[i] == '\\':
                i += 1
            elif t[i] == quote:
                places.append(i)
            i += 1
        for a, b in zip(places[::2], places[1::2]):
            if self.at <= b:
                if not around:
                    return a + 1, b
                b += 1
                end = b
                while end < eol and t[end].isspace():
                    end += 1
                while end == b and a > sol and t[a - 1].isspace():
                    a -= 1
                return a, end
        return None

    def _brackets(self, around, pair, count):
        t, a, depth = self.raw, self.at, 0
        if t[a:a + 1] == pair[1] or a == len(t):
            a -= 1
        for _ in range(count):
            while a >= 0:
                if t[a] == pair[1]:
                    depth += 1
                elif t[a] == pair[0]:
                    if not depth:
                        break
                    depth -= 1
                a -= 1
            a -= 1
        a += 1
        if a < 0 or t[a:a + 1] != pair[0]:
            return None
        b, depth = a + 1, 1
        while b < len(t):
            depth += (t[b] == pair[0]) - (t[b] == pair[1])
            if not depth:
                break
            b += 1
        else:
            return None
        if around:
            return a, b + 1
        # A bracket with its line to itself keeps it
        a += 1
        if t[a:a + 1] == '\n':
            a += 1
        i = b
        while i > a and t[i - 1] in ' \t':
            i -= 1
        b = i if i > a and t[i - 1] == '\n' else b
        return min(a, b), b

    # commands

    def _waiting(self):
        """Whether the next key is a character for the last one, not a command"""
        rest = COMMAND.fullmatch(self.pending)
        rest = rest[4] if rest else ''
        return rest[:1] in ('f', 'F', 't', 'T', 'r') or rest in ('i', 'a')

    def _press(self, ch, again):
        self.pending += ch
        n, op, m, rest = COMMAND.fullmatch(self.pending).groups()
        visual = self.mode[0] == 'V'
        if op and visual:
            op, rest = None, op + (m or '') + rest
        if not rest:
            return
        if len(rest) == 1 and (rest in 'gfFtT' or rest == 'r' and not op
                               or rest in 'ia' and (op or visual)):
            return
        count = int(n or 0) if not m else int(n or 1) * int(m)
        self.pending = ''
        # No keyboard count needs more, and a long one must not hold the screen up
        count = min(count, MOST)
        if visual:
            self._visual(rest, count, again)
        elif op:
            self._change(count, op + rest)
        elif rest == '.':
            self._repeat(count)
        elif rest in SHORT or rest[0] in 'iIaAoOrpPJ~':
            self._change(count, rest)
        elif rest == 'u':
            self._undo(count)
        elif rest == 'v' or rest == 'V':
            self.anchor, self.mode = self.at, 'VISUAL' if rest == 'v' else 'VISUAL LINE'
        elif rest in ('gj', 'gk'):
            for _ in range(min(count or 1, 200)):
                again('key', 'down' if rest == 'gj' else 'up')
        elif rest == '/':
            again('key', 'c-r')
        elif rest == '?':
            again('key', '?')
        else:
            self._go(rest, count, again)

    def _go(self, rest, count, again):
        got = self._motion(rest, count, False)
        if got:
            self.at = got[0]
            if rest[0] not in 'jk$':
                self.goal = None
            self._clamp()
        elif rest in 'jk' and self.mode == 'NORMAL':
            again('key', 'down' if rest == 'j' else 'up')

    def _undo(self, count):
        for _ in range(count or 1):
            if not self.undo():
                break
        self.goal = None
        self._clamp()

    def _change(self, count, keys):
        """A command the dot can repeat"""
        self._begin()
        done = self._run_command(count, keys)
        self.held = None
        if done and self.mode == 'NORMAL' and not self.replaying and keys[0] != 'y' \
                and keys != 'Y':
            self.last = count, keys, []
        if done or self.mode == 'INSERT':
            self.goal = None
        self._clamp()

    def _repeat(self, count):
        if not self.last:
            return
        was, keys, typed = self.last
        count = count or was
        if not isinstance(keys, tuple):
            self.last = count, keys, typed
        self.replaying = True
        self._begin()
        try:
            if isinstance(keys, tuple):
                self._again(keys)
            else:
                self._run_command(count, keys)
            if self.mode == 'INSERT':
                times = count if keys in ('i', 'I', 'a', 'A', 'o', 'O') else 1
                self._typed(1, '', typed)
                self._typed(times - 1, keys, typed)
                if self.at > self._sol():
                    self.at = before(self.raw, self.at)
        finally:
            self.replaying, self.held = False, None
            self._normal()

    def _run_command(self, count, keys):
        """Whether it did something"""
        t, one = self.raw, count or 1
        if keys in SHORT:
            if keys in 'xX' and self._sol() == self._eol():
                return False
            return self._operate(SHORT[keys][0], SHORT[keys][1:], count, keys)
        key = keys[0]
        if key in 'dcy<>':
            return self._operate(key, keys[1:], count, keys)
        if key in 'iIaA':
            a, b = self._sol(), self._eol()
            at = {'i': self.at, 'A': b, 'a': after(t, self.at) if self.at < b else b}.get(key)
            if key == 'I':
                at = a
                while at < b and t[at].isspace():
                    at += 1
            self._start(one, key, at)
        elif key in 'oO':
            at = self._eol() if key == 'o' else self._sol()
            self._splice(at, at, '\n')
            self._start(one, key, at + (key == 'o'))
        elif key == 'r':
            b = self.at
            for _ in range(one):
                if b >= self._eol():
                    return False
                b = after(t, b)
            new = '\n' if keys[1] == '\n' else keys[1] * one
            self._splice(self.at, b, new)
            if new != '\n':
                self.at -= len(keys[1])
        elif key == '~':
            b = self.at
            for _ in range(one):
                b = after(t, b) if b < self._eol() else b
            if b == self.at:
                return False
            self._splice(self.at, b, t[self.at:b].swapcase())
        elif key in 'pP':
            return self._put(key == 'p', one)
        elif key == 'J':
            return self._join(max(one, 2))
        return True

    def _operate(self, op, rest, count, keys):
        t, at = self.raw, self.at
        if rest == op:
            a = b = at
            if count > 1 and self._eol() == len(t):
                return False
            for _ in range((count or 1) - 1):
                if self._eol(b) == len(t):
                    break
                b = self._eol(b) + 1
            return self._apply(op, a, b, True, count, keys, at)
        if rest[0] in 'ia':
            got = self._object(rest, count or 1)
            if not got:
                return False
            return self._span(op, *got, count, keys, got[0])
        if rest in ('w', 'W') and op == 'c' and at < len(t) and not t[at].isspace():
            to, how = self._word_end(at, count or 1, rest == 'W', True), 'in'
        else:
            got = self._motion(rest, count, True) if len(rest) == 1 or rest == 'gg' \
                or rest[0] in 'fFtT' else None
            if not got:
                return False
            to, how = got
        a, b = min(at, to), max(at, to)
        if how == 'lines':
            return self._apply(op, a, b, True, count, keys, a)
        if how == 'in' and b < len(t):
            b = after(t, b)
        return self._span(op, a, b, count, keys, a, how == 'ex')

    def _span(self, op, a, b, count, keys, at, exclusive=True):
        """Part of a text that, by vim's rules, may still be whole lines"""
        t = self.raw
        indent = not t[self._sol(a):a].strip()
        if exclusive and b > a and t[b - 1] == '\n' and '\n' in t[a:b]:
            b -= 1
            if indent:
                return self._apply(op, a, b, True, count, keys, at)
        if op == 'd' and indent and '\n' in t[a:b] and not t[b:self._eol(b)].strip():
            return self._apply(op, a, b, True, count, keys, at)
        return self._apply(op, a, b, op in '<>', count, keys, at)

    def _apply(self, op, a, b, lines, count, keys, at):
        """The operator on a to b, or on every line they touch"""
        t = self.raw
        if op in '<>':
            return self._shift(a, b, 1 if op == '>' else -1)
        if lines:
            a, b = self._sol(a), self._eol(b)
        if op == 'y' or a < b or lines and t:
            Vim.register = t[a:b], lines
        if op == 'y':
            self.at = at
            return False
        if op == 'c':
            self._splice(a, b, '')
            self._start(count, keys, a)
        elif lines:
            self._cut_lines(a, b)
        else:
            self._splice(a, b, '')
            return a < b
        return True

    def _cut_lines(self, a, b):
        if b < len(self.raw):
            self._splice(a, b + 1, '')
        else:
            self._splice(max(a - 1, 0), b, '')
        self.at = self._first(min(a, len(self.raw)))

    def _shift(self, a, b, by):
        a, b = self._sol(a), self._eol(b)
        out = []
        for line in self.raw[a:b].split('\n'):
            body = line.lstrip(' \t')
            lead = line[:len(line) - len(body)]
            if by > 0:
                lead += ' ' * INDENT if line else ''
            elif lead[-1:] == '\t':
                lead = lead[:-1]
            else:
                lead = lead[:-1] if lead[-2:-1] == '\t' else lead[:-INDENT]
            out.append(lead + body)
        new = '\n'.join(out)
        if new != self.raw[a:b]:
            self._splice(a, b, new)
        self.at = self._first(a)
        return True

    def _join(self, lines):
        if self._eol() == len(self.raw):
            if lines > 2:
                self.at = self._sol()
            return False
        blank = False
        for _ in range(lines - 1):
            b = self._eol()
            if b == len(self.raw):
                break
            to = b + 1
            while to < len(self.raw) and self.raw[to] in ' \t':
                to += 1
            empty = to == len(self.raw) or self.raw[to] == '\n'
            gap = '' if empty or self.raw[to] == ')' or b == self._sol() or \
                self.raw[b - 1] in ' \t' and not blank else ' '
            blank = empty
            self._splice(b, to, gap)
            self.at = b
        return True

    def _put(self, below, count):
        text, lines = Vim.register
        if not text and not lines:
            return False
        if lines:
            if below:
                at = self._eol()
                self._splice(at, at, ('\n' + text) * count)
                self.at = self._first(at + 1)
            else:
                at = self._sol()
                self._splice(at, at, (text + '\n') * count)
                self.at = self._first(at)
            return True
        at = after(self.raw, self.at) if below and self.at < self._eol() else self.at
        self._splice(at, at, text * count)
        self.at = at if '\n' in text else before(self.raw, self.at)
        return True

    def _paste(self, text):
        """From the terminal. After the cursor, as vim: at the end of a text that is the end"""
        self.pending, text = '', self.pasted(text)
        if not text:
            return self._normal()
        self._begin()
        if self.mode[0] == 'V':
            a, b = self._selection()
            self._splice(a, b, '')
            self.mode = 'NORMAL'
        elif self._sol() < self.at < self._eol():
            self.at = after(self.raw, self.at)
        Editor.insert(self, text)
        self.held = None
        if text and self.at > self._sol():
            self.at = before(self.raw, self.at)
        self._normal()

    # visual mode

    def _selection(self):
        a, b = sorted((self.anchor, self.at))
        if self.mode == 'VISUAL LINE':
            return self._sol(a), self._eol(b)
        return a, after(self.raw, b) if b < len(self.raw) else b

    def _visual(self, rest, count, again):
        t = self.raw
        if rest in ('v', 'V'):
            mode = 'VISUAL' if rest == 'v' else 'VISUAL LINE'
            if self.mode == mode:
                self._normal()
            else:
                self.mode = mode
        elif rest == 'o':
            self.anchor, self.at, self.goal = self.at, self.anchor, None
        elif rest[0] in 'ia':
            got = self._object(rest, count or 1)
            if got and got[0] < got[1]:
                self.mode = 'VISUAL'
                if self.anchor == self.at or rest[1] not in 'wW':
                    self.anchor = got[0]
                self.at = before(t, got[1])
        elif rest[0] in 'dxycspPr~uU<>J':
            self._select(rest, count)
        else:
            self._go(rest, count, again)

    def _select(self, keys, count):
        a, b = self._selection()
        top = self.at if '\n' in self.raw[self.at:self.anchor] else a
        lines = self.mode == 'VISUAL LINE'
        part = self.raw[a:b]
        # For the dot: as many lines, or as many characters of the last one, from the cursor
        ends = part[-1:] == '\n' and not lines
        body = part[:-1] if ends else part
        size = body.count('\n'), len(list(self._each(body[body.rfind('\n') + 1:]))), ends
        self._begin()
        self.mode = 'NORMAL'
        self._on(keys, a, b, lines, count)
        if keys in ('~', 'u', 'U', 'y'):
            self.at = top
        self.held = None
        if keys not in ('y', 'p', 'P'):
            again = ('visual', keys, lines, *size)
            if self.typing:
                self.typing[1] = again
            else:
                self.last = count, again, []
        self.goal = None
        self._clamp()

    def _again(self, keys):
        _, keys, lines, breaks, size, ends = keys
        a = b = self.at
        for _ in range(breaks):
            if self._eol(b) == len(self.raw):
                break
            b = self._eol(b) + 1
        end = self._eol(b)
        for _ in range(0 if lines else size):
            b = after(self.raw, b) if b < end else end
        a, b = (self._sol(a), end) if lines else (a, min(b + ends, len(self.raw)))
        self._on(keys, a, b, lines, self.last[0])

    def _on(self, keys, a, b, lines, count):
        key, part = keys[0], self.raw[a:b]
        if key in 'dxycs':
            op = {'x': 'd', 's': 'c'}.get(key, key)
            self._apply(op, a, b, lines, 1, keys, a)
        elif key in '<>':
            for _ in range(count or 1):
                self._shift(a, max(a, b - (b > a and self.raw[b - 1] == '\n')),
                            1 if key == '>' else -1)
                b = min(b, len(self.raw))
        elif key == 'J':
            self.at = a
            self._join(max((part if lines else part[:-1]).count('\n') + 1, 2))
        elif key in 'pP':
            self._over(a, b, lines, part, key == 'p', count or 1)
        else:
            new = {'~': str.swapcase, 'u': str.lower, 'U': str.upper}.get(key)
            new = new(part) if new else ''.join(
                ch if ch == '\n' else keys[1] for ch in self._each(part))
            if new != part:
                self._splice(a, b, new)
            self.at = a

    @staticmethod
    def _each(text):
        i = 0
        while i < len(text):
            j = after(text, i)
            yield text[i:j]
            i = j

    def _over(self, a, b, lines, part, keep, count):
        text, whole = Vim.register
        if keep and (part or lines):
            Vim.register = part, lines
        if lines or not whole:
            new = '\n'.join([text] * count) if lines else text * count
            self._splice(a, b, new)
            self.at = self._first(a) if lines else \
                a if '\n' in text or not text else before(self.raw, self.at)
        else:
            self._splice(a, b, '\n' + (text + '\n') * count)
            self.at = self._first(a + 1)
