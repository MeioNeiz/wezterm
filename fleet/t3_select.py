"""Selecting with the mouse, and one click that copies an id. A part of t3_ui.App.

T3 has the mouse, so the terminal cannot select: this draws the selection itself. It is kept
as places in the text and not on the screen, so it stays on its words while output streams.
Only what was selected, or an id that was clicked, ever reaches the clipboard. A click on a
subagent opens it."""
import base64
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

from t3_paste import WHOLE
from t3_view import (
    ANSI, ASIDE, COLUMN, CONTROL, ENDASIDE, ENDWEB, JOIN, KEPT, RESET, SKIP, SOURCE, UNLINK, WEB,
    cell, keep, width)

# Around what a click copies, as CLICK is in kept rows. paint() takes these out and keeps the
# cells between them
LINK = '\x1b[9001;%dm'
PRIVATE = re.compile(r'\x1b\[900\d[0-9;]*m')
TOKEN = re.compile(r'\x1b\[[0-9;]*m|[^\x1b]')
JOINED, SOURCED, COLUMNED = (re.compile(re.escape(mark).replace('%d', r'(\d+)'))
                             for mark in (JOIN, SOURCE, COLUMN))
WORD = re.compile(r'[^\s()\[\]{}<>"\'`|,;│]+')
CHOSEN, UNCHOSEN = '\x1b[48;2;88;91;112m', '\x1b[49m'
END = 10**6
AGAIN = 0.4  # seconds, for a second and a third click
WAITS = 10  # seconds for a browser to say it cannot


def web(address):
    """One the terminal may open, else ''"""
    address = CONTROL.sub('', ''.join((address or '').split()))
    return quote(address, safe="%/:?#[]@!$&'()*+,;=~") \
        if re.match(r'https?://[^/]', address, re.I) else ''


def browser():
    """What opens a page in front of whoever clicks. None over ssh: it would open over there"""
    if os.getenv('SSH_CONNECTION'):
        return None
    # Not wslview: it puts the address into a line of PowerShell
    names = ('open',) if sys.platform == 'darwin' else ('brave', 'xdg-open')
    path = os.pathsep.join((os.getenv('PATH', ''), str(Path.home()/'.local/bin')))
    return next(filter(None, (shutil.which(n, path=path) for n in names)), None)


def linking(line):
    """A row with the terminal's links (OSC 8) for the marks, none open past its end. The id
    makes the parts of a wrapped one light up together"""
    if '\x1b[901' not in line:
        return line

    def mark(m):
        to = m[1] and web(KEPT.get(int(m[1])))
        return f'\x1b]8;id=t3-{m[1]};{to}\x1b\\' if to else '\x1b]8;;\x1b\\'
    return re.sub(r'\x1b\[901(?:0;(\d+)|1)m', mark, line) + '\x1b]8;;\x1b\\'


def parse(row, box=False):
    """(is it only decoration, what joins it to the row above or None, its own cells).
    A cell is (x, width, its source, its column in a table or 0). One of no width is what joins
    a column to its row above. box: lines drawn around things are not text either"""
    join, cells, x, aside, said, column = None, [], 0, False, None, 0
    for token in TOKEN.findall(row):
        if token[0] == '\x1b':
            aside = token == ASIDE or aside and token != ENDASIDE
            mark = SOURCED.fullmatch(token)
            said = KEPT.get(int(mark[1])) if mark else said
            if mark := COLUMNED.fullmatch(token):
                column = int(mark[1])
            elif mark := JOINED.fullmatch(token):
                between = KEPT.get(int(mark[1]), ' ')
                if column:
                    cells.append((x, 0, between, column))
                elif join is None:
                    join = between
            continue
        n = cell(token)
        if not n:
            if cells and not aside:
                cells[-1] = (*cells[-1][:2], cells[-1][2] + token, cells[-1][3])
            continue
        if not aside and not (box and '\u2500' <= token <= '\u257f'):
            cells.append((x, n, token if said is None else said, column))
        x, said = x + n, None
    skip = SKIP in row or box and not cells and x > 0
    return skip, join, cells


def parts(row):
    """Where each part of a table's row starts: [(x, its number as in COLUMN)]"""
    out, x = [], 0
    for text in re.split(r'(\x1b\[9009;\d+m)', row):
        mark = COLUMNED.fullmatch(text)
        if mark:
            out.append((x, int(mark[1])))
        else:
            x += width(text)
    return out


def invert(row, low, high, look=CHOSEN, end=None):
    """One solid block, margins and blanks too, as a terminal selects. Only the text is copied"""
    row += ' ' * (high - width(row))
    out, x, on, under = [], 0, False, ''
    for token in TOKEN.findall(row):
        if token[0] == '\x1b':
            out.append(token)
            under = '' if token == RESET else token if '[48;' in token else under
            if on and (token == RESET or '[48;' in token):
                out.append(look)
            continue
        n = cell(token)
        if n and (low < x + n and x < high) != on:
            on = not on
            out.append(look if on else end or under or UNCHOSEN)
        out.append(token)
        x += n
    return ''.join(out) + (end or under or UNCHOSEN) * on


class Select:
    def setup_select(self):
        self.links, self.hits, self.copied = [], {}, ('', 0)
        self.browsed = 0
        self.turned = set()  # rows a click has made the other way round from the rest
        # body: which rows of which text the screen shows. doc: all rows of a view but chat's
        self.sel = self.pressed = self.body = None
        self.doc, self.shown_items, self.raw = [], [], []
        self.pulled = 0

    # one click

    def copyable(self, what, value, text):
        self.links.append((what, value))
        return LINK % (len(self.links) - 1) + text + UNLINK

    def linked(self, y, line):
        """The row as the terminal gets it, its links kept as the cells they cover"""
        if '\x1b[900' not in line:
            self.hits.pop(y, None)
            return line
        out, x, open_, hits = [], 0, None, []
        for part in re.split(r'(\x1b\[900[0128](?:;\d+)?m)', line):
            if part.startswith('\x1b[9001;'):
                open_ = x, self.links[int(part[7:-1])]
            elif part.startswith('\x1b[9000;'):
                open_ = x, ('open', KEPT.get(int(part[7:-1])))
            elif part.startswith('\x1b[9008;'):
                whole = KEPT.get(int(part[7:-1]))
                what = 'path' if whole and whole[0] in '/~' else 'link' if whole and re.search(
                    '[/#]', whole) else 'name'
                open_ = (x, (what, whole)) if whole else None
                if web(whole):
                    out.append(WEB % keep(whole))
            elif part == UNLINK and not open_:
                # Said again at the start of a wrapped row
                pass
            elif part == UNLINK:
                hits.append((open_[0], x, *open_[1]))
                if web(open_[1][1]):
                    out.append(ENDWEB)
                open_ = None
            else:
                out.append(part)
                x += width(part)
        if open_:
            hits.append((open_[0], x, *open_[1]))
        self.hits[y] = hits
        return PRIVATE.sub('', ''.join(out))

    def hit(self, x, y):
        return next((h for h in self.hits.get(y, ()) if h[0] <= x < h[1]), None)

    def copy(self, text, note):
        data = base64.b64encode(text.encode('utf-8', 'replace')).decode()
        os.write(sys.stdout.fileno(), f'\x1b]52;c;{data}\x1b\\'.encode())
        self.copied = note, time.time() + 2

    def copied_note(self):
        return self.copied[0] if time.time() < self.copied[1] else ''

    # press, drag, release

    def pointer(self, kind, x, y):
        """Selects, copies, opens a subagent or a row, or puts the cursor in the box, and never
        anything else: it must not answer, send or scroll"""
        if self.frozen is not None:
            return
        p = self.pressed
        if kind == 'press':
            now, count = time.monotonic(), 1
            # A second click on an id is that id again, not the short word it is drawn as. But a
            # row that the first one opened may have a link here, which nobody clicked on
            if p and p['at'] == (x, y) and now - p['time'] < AGAIN and (
                    p['turned'] or not self.hit(x, y)):
                count = p['count'] % 3 + 1
            if count > 1 and p['turned']:
                # The first of two clicks on a word turned its row: back to what he clicked on
                self.turned, self.body, self.top, self.follow, self.unseen = p['turned']
                self.cache = {}
            self.sel = None
            self.pressed = dict(at=(x, y), time=now, count=count, down=True, turned=None,
                                place=self.place(x, y), hit=self.hit(x, y))
            if count > 1:
                self.select()
        elif p and p['down']:
            if not self.sel and (x, y) != p['at']:
                self.select()
            if self.sel:
                self.sel['at'] = x, y
            if kind == 'release':
                p['down'] = False
                self.released(x, y)

    def released(self, x, y):
        s = self.sel
        if s and s['count'] == 1 and (x, y) == self.pressed['at'] and not s['scrolled']:
            s = self.unselect()
        if not s:
            hit = self.hit(x, y)
            if (x, y) != self.pressed['at']:
                return
            if hit and hit[2] == 'open':
                if hit[3]:
                    self.open(hit[3])
            elif hit and web(hit[3]):
                # Not one that came under the pointer since, and not twice for a double click
                if (self.pressed['hit'] or ())[2:] == hit[2:] and \
                        self.pressed['time'] - self.browsed >= AGAIN:
                    self.browsed = self.pressed['time']
                    self.browse(web(hit[3]), hit[3])
            elif hit:
                self.copy(hit[3], f'copied {hit[2]}')
            elif not self.click_row():
                self.click_box(x, y)
            return
        s['b'] = self.pointed()
        text = self.picked_text()
        self.let_go()
        if text.strip():
            self.copy(text, f'copied {len(text)} character' + 's' * (len(text) != 1))
        else:
            self.sel = None

    def browse(self, url, said):
        command, key = browser(), 'cmd' if sys.platform == 'darwin' else 'ctrl'
        if not command:
            self.copy(said, f'copied link, {key}-click opens it')
            return

        def run():
            # From / as brave takes what is a file here for one. The first browser stays till it is
            # closed, so it is neither waited for nor ended with the window
            child = subprocess.Popen([command, url], cwd='/', start_new_session=True,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
            try:
                if child.wait(WAITS):
                    raise OSError(child.returncode)
            except subprocess.TimeoutExpired:
                pass

        def done(result):
            if isinstance(result, Exception):
                self.copy(said, f'not opened, copied link, {key}-click opens it')
        # All of it: a label can say anything
        self.say(f'Opening {url}', 5)
        self.apart(run, done)

    def click_row(self):
        """Opens what ctrl-o opens, for the one row, and closes it by its first line only: lower
        down a click may be the first of two on a word, or just bring the keyboard here"""
        view, where, _ = self.pressed['place']
        items, limit = self.shown_items, self.size[1] - self.inset
        if not view.startswith('chat') or where[1] == END:
            return False
        name, n = where[0]
        i = next((i for i, item in enumerate(items) if item['id'] == name), None)
        if i is None or items[i].get('childThreadId'):
            return False
        rows = [ANSI.sub('', row).strip() for row in self.lines(items, i, limit)]
        if not any(rows[n:n + 1]) or self.expanded != (name in self.turned) and any(rows[:n]):
            return False
        was = self.turned, self.body, self.top, self.follow, self.unseen
        self.turned, self.cache = self.turned ^ {name}, {}
        now = [ANSI.sub('', row).strip() for row in self.lines(items, i, limit)]
        if now == rows:
            self.turned = was[0]
            return False
        # It opens downwards, under the pointer. The end is followed again if it is still in
        # sight, which is known once T3 has sent the output
        self.pressed['turned'] = was
        self.top, self.follow = self.page_top or self.top, False
        self.scrolled = self.bodies.get((name, items[i].get('updatedAt')), 0) is not None
        return True

    def click_box(self, x, y):
        """The cursor to where the message box was clicked, and the keyboard with it"""
        if not self.boxed or self.box_y is None:
            return
        box, editor, rows, start = self.boxed
        if not 0 <= y - self.box_y < len(box) or x < self.inset:
            return
        row, column = y - self.box_y + start, x - self.inset - 2
        at = editor.under(rows, row, column)
        editor.click(at)
        if editor.raw[at:at + 1] in WHOLE and at < rows[row][1] and \
                column >= editor.wide(rows[row][0], at):
            editor.unfold(at)
        if self.seek:
            self.end_seek()
        if self.focus and not self.focus['sent']:
            self.waved, self.focus = self.focus['id'], None

    def select(self):
        p = self.pressed
        view, where, span = p['place']
        self.sel = dict(view=view, a=where, b=where, count=p['count'], at=p['at'], span=span,
                        dragging=True, scrolled=False, live=self.follow,
                        held=list(self.raw) if view == 'screen' else None)

    def let_go(self):
        s = self.sel
        s['dragging'] = False
        if s['live'] and not s['scrolled'] and s['view'].startswith('chat'):
            self.follow, self.unseen = True, 0

    def unselect(self):
        if self.sel and self.sel['dragging']:
            self.let_go()
        self.sel = None

    # places: (view, (which row, x in that row), the columns a selection there may use)

    def place(self, x, y):
        body = self.body
        if body and body['rows'] and body['y'] <= y < body['y'] + body['height']:
            if x >= body['x']:
                return body['view'], self.in_body(x, y), None
            return 'screen', (y, x), (0, body['x'])
        return 'screen', (y, x), (0, END)

    def in_body(self, x, y):
        body = self.body
        i = y - body['y']
        if i < 0:
            return body['rows'][0], 0
        if i >= len(body['rows']):
            return body['rows'][-1], END
        return body['rows'][i], max(0, x - body['x'])

    def pointed(self):
        s = self.sel
        x, y = s['at']
        if s['view'] != 'screen':
            return self.in_body(x, y)
        return max(0, min(y, len(s['held']) - 1)), min(max(x, s['span'][0]), s['span'][1] - 1)

    def order(self, row):
        if isinstance(row, int):
            return row
        i = self.sel['index'].get(row[0])
        return None if i is None else (i, row[1])

    def around(self, row):
        """(all rows of the text this one is in, its number there, a number's row)"""
        if isinstance(row, int):
            return (self.sel['held'] or self.doc), row, lambda n: n
        items, i = self.shown_items, self.sel['index'][row[0]]
        rows = self.lines(items, i, self.size[1] - self.inset)
        return rows, min(row[1], len(rows) - 1), lambda n: (row[0], n)

    def unit(self, where, count):
        """The word or the line at a place, as its two ends. A wrapped line is one line"""
        rows, n, name = self.around(where[0])
        box = self.sel['view'] == 'screen'
        first = last = n
        while first > 0 and parse(rows[first])[1] is not None:
            first -= 1
        while last + 1 < len(rows) and parse(rows[last + 1])[1] is not None:
            last += 1
        if count == 3 and '\x1b[9009' in rows[n]:
            return (name(first), 0), (name(last), END)
        text, spots, here, found = '', [], None, []
        for i in range(first, last + 1):
            _, join, cells = parse(rows[i], box)
            if i > first:
                found.append((0, join, None, False))
            found += [(column, char, (name(i), x), i == n and x <= where[1] < x + w)
                      for x, w, char, column in cells]
        for _, char, spot, under in sorted(found, key=lambda f: f[0]):
            # Words that stand for a text have it in their first cell
            here = len(text) - (not char) if under else here
            text += char
            spots += [spot] * len(char)
        words = [m for m in (WORD if count == 2 else re.compile(r'\S.*\S|\S')).finditer(text)
                 if count == 3 or here is not None and m.start() <= here < m.end()]
        if not words:
            return where, where
        return spots[words[0].start()], spots[words[0].end() - 1]

    def ends(self):
        s = self.sel
        places = [s['a'], s['b']]
        if s['view'].startswith('chat'):
            s['index'] = {item['id']: i for i, item in enumerate(self.shown_items)}
            if any(row[0] not in s['index'] for row, _ in places):
                return None
        if s['count'] > 1:
            places = [end for p in places for end in self.unit(p, s['count'])]
        places.sort(key=lambda p: (self.order(p[0]), p[1]))
        places = [self.piece(places[0], -1), self.piece(places[-1], 1)]
        s['cell'] = self.one_cell(places[0], places[-1])
        return places[0], places[-1]

    def piece(self, where, step):
        """Out to the end of words that stand for one text, such as a folded paste: it is in the
        first cell, so without that one the rest would copy as nothing"""
        rows, n, name = self.around(where[0])
        box, spots, at = self.sel['view'] == 'screen', [], None
        if '\x1b[9009' in rows[n]:
            return where
        while 0 <= n < len(rows):
            _, join, cells = parse(rows[n], box)
            row = [((name(n), x), char, w) for x, w, char, _ in cells if w]
            if at is None:
                spots, at = row, next((i for i, ((_, x), _, w) in enumerate(row)
                                       if x <= where[1] < x + w), None)
                if at is None:
                    return where
            elif step < 0:
                spots, at = row, len(row)
            else:
                spots, at = [spots[at], *row], 0
            if step < 0:
                at -= bool(at == len(spots))
                while at > 0 and not spots[at][1]:
                    at -= 1
                if at < 0 or spots[at][1] or join is None:
                    break
            else:
                while at + 1 < len(spots) and not spots[at + 1][1]:
                    at += 1
                if at + 1 < len(spots) or n + 1 == len(rows) or parse(rows[n + 1], box)[1] is None:
                    break
            n += step
        return spots[at][0] if at >= 0 and spots else where

    def one_cell(self, a, b):
        """The number of a table's cell with both ends in it, else None. Then only its text is
        selected, and not what the other columns have in these rows"""
        (rows, first, _), (same, last, _) = self.around(a[0]), self.around(b[0])
        if rows is not same or '\x1b[9009' not in rows[first] or \
                any(parse(row)[1] is None for row in rows[first + 1:last + 1]):
            return None
        # Right of the table is its last column
        at = [max([part for part in parts(rows[n]) if part[1] and part[0] <= x],
                  default=(0, 0))[1] for n, x in ((first, a[1]), (last, b[1]))]
        return at[0] + (at[0] + 1) % 3 if 0 not in at and (at[0] - 1) // 3 == (at[1] - 1) // 3 \
            else None

    def reach(self, row, ends):
        """The columns selected in a row"""
        at, (a, b) = self.order(row), ends
        low, high = self.order(a[0]), self.order(b[0])
        if not low <= at <= high:
            return None
        left, right = self.sel['span'] or (0, END)
        return a[1] if at == low else left, b[1] + 1 if at == high else right

    def picked_text(self):
        ends = self.ends()
        if not ends:
            return ''
        (first, _), (last, _) = ends
        if isinstance(first, int):
            rows = list(enumerate(self.sel['held'] or self.doc))[first:last + 1]
        else:
            index, rows = self.sel['index'], []
            for i in range(index[first[0]], index[last[0]] + 1):
                lines = self.lines(self.shown_items, i, self.size[1] - self.inset)
                rows += [((self.shown_items[i]['id'], n), line) for n, line in enumerate(lines)]
        lines, one = [], self.sel['cell']
        for name, row in rows:
            reach = self.reach(name, ends)
            skip, join, cells = parse(row, self.sel['view'] == 'screen')
            if not reach or skip:
                continue
            if join is None or not lines:
                lines.append([])
            else:
                lines[-1].append((0, join))
            for x, w, char, column in cells:
                if w and reach[0] < x + w and x < reach[1] or not w and reach[0] <= x and (
                        column == 1 or any(c and (c == column or column % 3 == 1)
                                           for c, _ in lines[-1])):
                    if not one:
                        lines[-1].append((column, char))
                    elif column == one:
                        lines[-1].append((column, '|' if char == '\\|' else char))
        return '\n'.join(''.join(char for _, char in sorted(line, key=lambda c: c[0])).rstrip(' \t')
                         for line in lines).rstrip().lstrip('\n')

    # while it is drawn

    def highlight(self, rows):
        self.raw, s = rows, self.sel
        if not s:
            return rows
        if s['view'] == 'screen':
            if s['dragging']:
                self.raw = rows = s['held']
        elif not self.body or self.body['view'] != s['view'] or not self.body['rows']:
            self.sel = None
            return rows
        if s['dragging']:
            s['b'] = self.pointed()
        ends = self.ends()
        if ends and s['view'] == 'screen' and not s['dragging'] and \
                rows[ends[0][0]:ends[1][0] + 1] != s['held'][ends[0][0]:ends[1][0] + 1]:
            ends = None
        if not ends:
            self.sel = None
            return rows
        out = list(rows)
        shown = enumerate(rows) if s['view'] == 'screen' else \
            ((self.body['y'] + i, name) for i, name in enumerate(self.body['rows']))
        left = 0 if s['view'] == 'screen' else self.body['x']
        for y, name in shown:
            reach = self.reach(y if s['view'] == 'screen' else name, ends)
            if reach and y < len(out):
                low, high = reach[0] + left, min(reach[1] + left, self.size[1])
                if s['cell']:
                    at = parts(out[y])
                    i = next((i for i, part in enumerate(at) if part[1] == s['cell']), None)
                    low, high = (max(low, at[i][0]), min(high, at[i + 1][0])) if i is not None \
                        else (0, 0)
                out[y] = invert(out[y], low, high)
        return out

    def pulling(self):
        """Rows to scroll while the mouse is held above or below the text"""
        s = self.sel
        if not s or not s['dragging'] or s['view'] == 'screen' or not self.body:
            return 0
        y, top = s['at'][1], self.body['y']
        over = min(y - top, 0) or max(y - top - self.body['height'] + 1, 0)
        return max(-5, min(5, over))

    def pull(self, now):
        n = self.pulling()
        if not n or now < self.pulled:
            return False
        self.pulled, self.sel['scrolled'] = now + 0.05, True
        self.scroll_view(self.sel['view'], n)
        return True
