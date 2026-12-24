"""Terminal input for the T3 UI: bytes to keys, and a multiline editor"""
import itertools
import re
import time

from t3_images import FIRST, MARK, spelled
from t3_paste import FOLD, WHOLE, label, long, pasted, refold, unfold
from t3_view import CONTROL, SOURCE, TEAL, cell, keep, width

KEYS = {'A': 'up', 'B': 'down', 'C': 'right', 'D': 'left', 'H': 'home', 'F': 'end', 'Z': 's-tab'}
TILDE = {'1': 'home', '3': 'delete', '4': 'end', '5': 'pgup', '6': 'pgdn', '7': 'home',
         '8': 'end'}
PLAIN = {13: 'enter', 10: 'c-j', 9: 'tab', 127: 'backspace', 8: 'backspace', 0: 'c-space',
         31: 'c-_'}
MODS = {'2': 's-', '3': 'm-', '4': 's-', '5': 'c-', '6': 'c-', '7': 'c-'}
PASTE, PASTED = b'\x1b[200~', b'\x1b[201~'


class Keys:
    """feed() bytes, get (kind, value): key, text, paste or wheel. A lone escape is only
    known by the silence after it, so the caller calls flush() when that has passed"""

    def __init__(self):
        self.buffer = b''

    def feed(self, data):
        self.buffer += data
        out = []
        while self.buffer:
            got = self._next()
            if got is None:
                break
            if got[0]:
                out.append(got)
        return out

    def flush(self):
        if self.buffer[:1] != b'\x1b' or self.buffer.startswith(PASTE):
            return []
        rest, self.buffer = self.buffer[1:], b''
        return [('key', 'esc')] + self.feed(rest)

    def _cut(self, n):
        out, self.buffer = self.buffer[:n], self.buffer[n:]
        return out

    def _next(self):
        b = self.buffer
        if b.startswith(PASTE):
            end = b.find(PASTED)
            if end < 0:
                return None
            text = b[len(PASTE):end].decode('utf-8', 'replace')
            self._cut(end + len(PASTED))
            text = FOLD.sub('\ufffd', MARK.sub('\ufffd', text))
            return 'paste', text.replace('\r\n', '\n').replace('\r', '\n')
        if b[0] == 0x1b:
            return self._escape(b)
        if b[0] < 32 or b[0] == 127:
            self._cut(1)
            return 'key', PLAIN.get(b[0]) or 'c-' + chr(b[0] + 96)
        end = re.search(rb'[\x00-\x1f\x7f]', b)
        run = b[:end.start()] if end else b
        try:
            text = run.decode()
            self._cut(len(run))
        except UnicodeDecodeError as error:
            if error.start == 0:
                if len(run) - error.start < 4 and error.reason == 'unexpected end of data':
                    return None
                self._cut(1)
                return '', ''
            text = run[:error.start].decode()
            self._cut(error.start)
        return 'text', FOLD.sub('\ufffd', MARK.sub('\ufffd', text))

    def _escape(self, b):
        if len(b) == 1:
            return None
        if b[1:2] == b'[':
            m = re.match(rb'\x1b\[([0-?]*)([ -/]*)([@-~])', b)
            if not m:
                return None if len(b) < 64 else (self._cut(1), ('', ''))[1]
            self._cut(m.end())
            return self._csi(m[1].decode(), m[3].decode())
        if b[1:2] == b'O':
            if len(b) < 3:
                return None
            self._cut(3)
            return 'key', KEYS.get(chr(b[2]), '')
        if b[1] == 0x1b:
            self._cut(1)
            return 'key', 'esc'
        if b[1] < 128:
            self._cut(2)
            name = PLAIN.get(b[1]) or (chr(b[1]) if b[1] > 31 else 'c-' + chr(b[1] + 96))
            return 'key', 'm-' + name
        self._cut(1)
        return 'key', 'esc'

    def _csi(self, args, final):
        if args[:1] == '<' and final in 'Mm':
            match = re.fullmatch(r'<(\d{1,3});(\d{1,6});(\d{1,6})', args)
            if not match:
                return '', ''
            button, x, y = map(int, match.groups())
            kind = {0: 'press' if final == 'M' else 'release', 32: 'drag'}.get(button)
            if kind:
                return kind, (x - 1, y - 1)
            if final != 'M':
                return '', ''
            return ('wheel', -1 if button == 64 else 1) if button in (64, 65) else ('', '')
        parts = args.split(';')
        mod = MODS.get(parts[1].split(':')[0], '') if len(parts) > 1 else ''
        if final == 'u':
            code = parts[0].split(':')[0] or '0'
            # Else a terminal's answer about its keyboard, or no character
            code = int(code) if re.fullmatch(r'\d{1,7}', code) else 0
            if not code or code > 0x10ffff or 0xd800 <= code < 0xe000:
                return '', ''
            name = PLAIN.get(code) or ('esc' if code == 27 else chr(code))
            return 'key', mod + name
        name = TILDE.get(parts[0]) if final == '~' else KEYS.get(final)
        return ('key', mod + name) if name else ('', '')


def joined(text, i):
    """Whether the characters either side of i make one: an accent, a skin tone, a flag"""
    a, b = text[i - 1], text[i]
    if b < '\u0300' or a == '\n':
        return False
    if '\U0001f1e6' <= b <= '\U0001f1ff':
        start = i
        while start and '\U0001f1e6' <= text[start - 1] <= '\U0001f1ff':
            start -= 1
        return (i - start) % 2 == 1
    return a == '\u200d' or not cell(b) or '\U0001f3fb' <= b <= '\U0001f3ff'


def after(text, i):
    i += 1
    while i < len(text) and joined(text, i):
        i += 1
    return min(i, len(text))


def before(text, i):
    i -= 1
    while i > 0 and joined(text, i):
        i -= 1
    return max(i, 0)


TAB, IMAGES = 4, chr(FIRST)


def drawn(text, before=0, folds=0):
    """A tab stays one in the text, is always this wide in the box and copies as a tab. So is a
    folded paste. before, folds: how many images and pastes are in front of this part of the text"""
    count = itertools.count(folds + 1)

    def words(m):
        whole = WHOLE[m[0]]
        first, *rest = label(whole, next(count))
        return TEAL + SOURCE % keep(whole) + first + ''.join(
            SOURCE % 0 + ch for ch in rest) + '\x1b[39m'
    text = text.replace('\t', SOURCE % 1 + ' ' + (SOURCE % 0 + ' ') * (TAB - 1))
    return FOLD.sub(words, spelled(text, before, TEAL, '\x1b[39m'))


def flat(text):
    """For a box of one line"""
    return re.sub(r'\s', ' ', text.expandtabs(TAB))


class Editor:
    """`text` is what it says. `raw`, which `at` counts in, has one character for a long paste"""
    STEP, PAUSE, UNDOS = 20, 1, 500
    mode = status = ''
    top = 0  # the first row the box shows

    def take(self, kind, value, again):
        """True when the key needs nothing more. t3_vim has more of its own"""
        if kind != 'paste':
            return False
        self.put(value)
        return True

    def put(self, value):
        """A paste"""
        self.run = None
        self.insert(self.pasted(value))
        self.run = None

    def pasted(self, text):
        """What to insert for it. The same once more opens the one that is there"""
        text = CONTROL.sub('', text)
        if not self.folds or not long(text):
            return text
        for i in (self.at - 1, self.at):
            if WHOLE.get(self.raw[max(i, 0):i + 1]) == text:
                self.unfold(i)
                return ''
        return pasted(text)

    def unfold(self, i):
        self.run = self.column = None
        self._splice(i, i + 1, WHOLE[self.raw[i]])
        self.run = None

    @property
    def text(self):
        if self.whole[0] is not self.raw:
            self.whole = self.raw, unfold(self.raw)
        return self.whole[1]

    @property
    def place(self):
        """Where the cursor is in `text`"""
        return len(unfold(self.raw[:self.at]))

    def after_paste(self):
        return self.raw[max(self.at - 1, 0):self.at] in WHOLE

    def shown(self, a, b):
        """That part of the text as the screen has it"""
        part = self.raw[a:b]
        return drawn(part, len(MARK.findall(self.raw, 0, a)) if MARK.search(part) else 0,
                     len(FOLD.findall(self.raw, 0, a)) if FOLD.search(part) else 0)

    def wide(self, a, b):
        return width(Editor.shown(self, a, b))

    def __init__(self, text='', at=None, folds=False):
        self.killed, self.folds, self.whole = '', folds, (None, '')
        self.set(text, at)

    def set(self, text, at=None):
        """Another text, which undo does not go behind: history has its own way back"""
        self.raw = refold(text) if self.folds else FOLD.sub('\ufffd', text)
        self.at = len(self.raw)
        if at is not None:
            self.at = max(0, min(at, len(text)))
            for m in FOLD.finditer(self.raw):
                if m.start() >= self.at:
                    break
                # Inside one that was open then: behind it
                self.at = max(self.at - len(unfold(m[0])) + 1, m.end())
        self.column = None
        # Undo steps of (where, removed, length put in, cursor before). The last one still
        # takes typing while run holds: its size, where it left the cursor, and when
        self.steps, self.run = [], None

    def to_end(self):
        self.at = len(self.raw)

    def insert(self, text):
        text = CONTROL.sub('', text)
        self._splice(self.at, self.at, text, typed=True)
        self.column = None

    def _splice(self, a, b, text, typed=False):
        if a == b and not text:
            return
        now, size = time.monotonic(), max(len(text), b - a)
        big = size > self.STEP or '\n' in text
        join = False
        if typed and self.run:
            had, at, when = self.run
            word = a and self.raw[a - 1].isspace() and not text[:1].isspace()
            join = (at == self.at and now - when < self.PAUSE and not big
                    and (had < self.STEP or (text and not word)))
            size += had if join else 0
        if not join:
            self._step()
        self.steps[-1].append((a, self.raw[a:b], len(text), self.at))
        self.raw = self.raw[:a] + text + self.raw[b:]
        self.at = a + len(text)
        self.run = (size, self.at, now) if typed and not big else None

    def swap(self, old, new):
        """Not typed, so the cursor stays with what it was at"""
        for a in reversed([m.start() for m in re.finditer(re.escape(old), self.raw)]):
            at, self.run = self.at, None
            self._splice(a, a + len(old), new)
            self.at = at if at <= a else at + len(new) - len(old)
        self.run = None

    def become(self, text):
        """All of it another, which one undo takes back"""
        self.run = self.column = None
        self._splice(0, len(self.raw), refold(text) if self.folds else text)
        self.run = None

    def _step(self):
        self.steps.append([])
        del self.steps[:-self.UNDOS]

    def undo(self):
        if not self.steps:
            return False
        for a, gone, size, at in reversed(self.steps.pop()):
            self.raw = self.raw[:a] + gone + self.raw[a + size:]
            self.at = at
        self.run = None
        return True

    def _line(self):
        start = self.raw.rfind('\n', 0, self.at) + 1
        end = self.raw.find('\n', self.at)
        return start, len(self.raw) if end < 0 else end

    def _word(self, step):
        i = self.at
        if step < 0:
            while i and not self.raw[i - 1].isalnum():
                i -= 1
                if MARK.match(self.raw[i]) or FOLD.match(self.raw[i]):
                    return i
            while i and self.raw[i - 1].isalnum():
                i -= 1
        else:
            while i < len(self.raw) and not self.raw[i].isalnum():
                i += 1
                if MARK.match(self.raw[i - 1]) or FOLD.match(self.raw[i - 1]):
                    return i
            while i < len(self.raw) and self.raw[i].isalnum():
                i += 1
        return i

    def _delete(self, a, b, keep=False):
        if keep:
            self.killed = self.raw[a:b]
        self._splice(a, b, '', typed=not keep)

    def layout(self, limit):
        """Visual rows as (start, end), a cursor past the last cell going to a new row"""
        rows, start, images, pastes = [], 0, 0, 0
        for line in self.raw.split('\n'):
            at, used = start, 0
            for i, ch in enumerate(line, start):
                if ch in WHOLE:
                    pastes += 1
                    w = len(label(WHOLE[ch], pastes))
                elif ch < IMAGES:
                    w = TAB if ch == '\t' else cell(ch)
                else:
                    images += 1
                    w = len(f'[Image {images}]')
                while used and used + w > limit:
                    # Break after the last space when the row has one
                    space = self.raw.rfind(' ', at, i)
                    cut = space + 1 if space > at else i
                    rows.append((at, cut))
                    at, used = cut, self.wide(cut, i)
                used += w
            rows.append((at, start + len(line)))
            start += len(line) + 1
        return rows

    def row(self, rows):
        for i in range(len(rows) - 1, -1, -1):
            if rows[i][0] <= self.at:
                return i
        return 0

    def vertical(self, step, limit):
        """False at the first or last row, for the caller to use the key for history"""
        rows = self.layout(limit)
        i = self.row(rows)
        if not 0 <= i + step < len(rows):
            return False
        if self.column is None:
            self.column = self.wide(rows[i][0], self.at)
        self.at = self.under(rows, i + step, self.column)
        return True

    def under(self, rows, i, column):
        """The place in the text at a column of a row"""
        a, b = rows[i]
        used, at = 0, a
        while at < b:
            to = after(self.raw, at)
            used += self.wide(at, to)
            if used > column:
                break
            at = to
        # The end of a wrapped row is the start of the next one
        if at == b and i + 1 < len(rows) and rows[i + 1][0] == b and b > a:
            at = before(self.raw, at)
        return at

    def click(self, at):
        self.at, self.column = at, None

    def key(self, name):
        """True when the key was an editing one"""
        if name not in ('up', 'down'):
            self.column = None
        a, b = self._line()
        if name == 'backspace':
            self._delete(before(self.raw, self.at), self.at)
        elif name in ('delete', 'c-d'):
            self._delete(self.at, after(self.raw, self.at))
        elif name in ('left', 'c-b'):
            self.at = before(self.raw, self.at)
        elif name in ('right', 'c-f'):
            self.at = after(self.raw, self.at)
        elif name in ('c-left', 'm-b', 'm-left'):
            self.at = self._word(-1)
        elif name in ('c-right', 'm-f', 'm-right'):
            self.at = self._word(1)
        elif name in ('home', 'c-a'):
            self.at = a
        elif name in ('end', 'c-e'):
            self.at = b
        elif name in ('c-w', 'm-backspace', 'c-backspace'):
            self._delete(self._word(-1), self.at, True)
        elif name == 'm-d':
            self._delete(self.at, self._word(1), True)
        elif name in ('c-_', 'c--'):
            self.undo()
        elif name == 'c-u':
            self._delete(a if a < self.at else max(a - 1, 0), self.at, True)
        elif name == 'c-k':
            self._delete(self.at, b if b > self.at else min(b + 1, len(self.raw)), True)
        elif name == 'c-y':
            self.run = None
            self.insert(self.killed)
            self.run = None
        else:
            return False
        return True
