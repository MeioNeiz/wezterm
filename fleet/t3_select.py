"""Selecting with the mouse, and one click that copies an id. A part of t3_ui.App.

T3 has the mouse, so the terminal cannot select: this draws the selection itself. It is kept
as places in the text and not on the screen, so it stays on its words while output streams.
Only what was selected, or an id that was clicked, ever reaches the clipboard."""
import base64
import os
import re
import sys
import time

from t3_view import (
    ASIDE, ENDASIDE, JOIN, KEPT, RESET, SKIP, SOURCE, UNLINK, cell, width)

# Around what a click copies, as CLICK is in kept rows. paint() takes these out and keeps the
# cells between them
LINK = '\x1b[9001;%dm'
PRIVATE = re.compile(r'\x1b\[900\d[0-9;]*m')
TOKEN = re.compile(r'\x1b\[[0-9;]*m|[^\x1b]')
JOINED, SOURCED = (re.compile(re.escape(mark).replace('%d', r'(\d+)')) for mark in (JOIN, SOURCE))
WORD = re.compile(r'[^\s()\[\]{}<>"\'`|,;│]+')
CHOSEN, UNCHOSEN = '\x1b[48;2;88;91;112m', '\x1b[49m'
END = 10**6
AGAIN = 0.4  # seconds, for a second and a third click


def parse(row, box=False):
    """(is it only decoration, what joins it to the row above or None, its own cells).
    A cell is (x, width, its source). box: lines drawn around things are not text either"""
    join, cells, x, aside, said = JOINED.search(row), [], 0, False, None
    for token in TOKEN.findall(row):
        if token[0] == '\x1b':
            aside = token == ASIDE or aside and token != ENDASIDE
            mark = SOURCED.fullmatch(token)
            said = KEPT.get(int(mark[1])) if mark else said
            continue
        n = cell(token)
        if not n:
            if cells and not aside:
                cells[-1] = (*cells[-1][:2], cells[-1][2] + token)
            continue
        if not aside and not (box and '\u2500' <= token <= '\u257f'):
            cells.append((x, n, token if said is None else said))
        x, said = x + n, None
    skip = SKIP in row or box and not cells and x > 0
    return skip, KEPT.get(int(join[1]), ' ') if join else None, cells


def invert(row, low, high):
    """One solid block, margins and blanks too, as a terminal selects. Only the text is copied"""
    row += ' ' * (high - width(row))
    out, x, on, under = [], 0, False, ''
    for token in TOKEN.findall(row):
        if token[0] == '\x1b':
            out.append(token)
            under = '' if token == RESET else token if '[48;' in token else under
            if on and (token == RESET or '[48;' in token):
                out.append(CHOSEN)
            continue
        n = cell(token)
        if n and (low < x + n and x < high) != on:
            on = not on
            out.append(CHOSEN if on else under or UNCHOSEN)
        out.append(token)
        x += n
    return ''.join(out) + (under or UNCHOSEN) * on


class Select:
    def setup_select(self):
        self.links, self.hits, self.copied = [], {}, ('', 0)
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
        for part in re.split(r'(\x1b\[900[128](?:;\d+)?m)', line):
            if part.startswith('\x1b[9001;'):
                open_ = x, self.links[int(part[7:-1])]
            elif part.startswith('\x1b[9008;'):
                whole = KEPT.get(int(part[7:-1]))
                what = 'path' if whole and whole[0] in '/~' else 'link' if whole and re.search(
                    '[/#]', whole) else 'name'
                open_ = (x, (what, whole)) if whole else None
            elif part == UNLINK and not open_:
                # Said again at the start of a wrapped row
                pass
            elif part == UNLINK:
                hits.append((open_[0], x, *open_[1]))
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
        """Selects or copies, and never anything else: it must not answer, send or move"""
        if self.frozen is not None:
            return
        p = self.pressed
        if kind == 'press':
            now, count = time.monotonic(), 1
            # A second click on an id is that id again, not the short word it is drawn as
            if p and p['at'] == (x, y) and now - p['time'] < AGAIN and not self.hit(x, y):
                count = p['count'] % 3 + 1
            self.sel = None
            self.pressed = dict(at=(x, y), time=now, count=count, down=True,
                                place=self.place(x, y))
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
            if hit and (x, y) == self.pressed['at']:
                self.copy(hit[3], f'copied {hit[2]}')
            return
        s['b'] = self.pointed()
        text = self.picked_text()
        self.let_go()
        if text.strip():
            self.copy(text, f'copied {len(text)} character' + 's' * (len(text) != 1))
        else:
            self.sel = None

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
        text, spots, here = '', [], None
        for i in range(first, last + 1):
            _, join, cells = parse(rows[i], box)
            if i > first:
                text += join
                spots += [None] * len(join)
            for x, w, char in cells:
                if i == n and x <= where[1] < x + w:
                    here = len(text)
                text += char
                spots += [(name(i), x)] * len(char)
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
        return places[0], places[-1]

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
        out = None
        for name, row in rows:
            reach = self.reach(name, ends)
            skip, join, cells = parse(row, self.sel['view'] == 'screen')
            if not reach or skip:
                continue
            piece = ''.join(char for x, w, char in cells if reach[0] < x + w and x < reach[1])
            out = piece if out is None else out + join + piece if join is not None else \
                out.rstrip(' \t') + '\n' + piece
        return (out or '').rstrip().lstrip('\n')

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
                out[y] = invert(out[y], reach[0] + left,
                                min(reach[1] + left, self.size[1]))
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
