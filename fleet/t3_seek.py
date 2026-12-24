"""Finding text in the open talk, and going to one's own messages in it. A part of t3_ui.App.

Claude Code has it in its transcript, with / n N { and }. Our box is always there and those are
letters in it, so alt-up, alt-down or /find begin it, and esc or any other key ends it. Letters it
took that turn out to begin a word go into the box with the rest.

What is searched is the talk as drawn: what is found can be shown. A long one is drawn bit by
bit, from what is on the screen upwards."""
import re
import time

from t3_input import Editor, flat
from t3_select import SOURCED, invert, parse
from t3_view import ANSI, COLUMN, DIM, FAINT, MAUVE, RESET, YELLOW, clean, fit, from_agent, rgb, width

SLICE = .012  # s of searching between two looks at the keyboard
AT_ONCE = .4  # s for a key that needs more of the talk than was searched
TYPING = .4  # s between two letters of a word
FOUND, HERE, NOT_HERE = rgb(0x6b5a34, 48), '\x1b[7m', '\x1b[27m'
DRAWN = re.compile('[\\s\u2500-\u257f]')


def spans(rows, words):
    """Where the words are in an item's rows, each as [(row, from, to)]. Blanks and line ends
    are all one space. A wrapped line or a table's cell is read as one"""
    words = ' '.join(words.split()).lower()
    if not words:
        return []
    table = any(COLUMN[:6] in row for row in rows)
    if not table and DRAWN.sub('', words) not in \
            DRAWN.sub('', ''.join(ANSI.sub('', row) for row in rows)).lower():
        return []
    lines = []
    for n, row in enumerate(rows):
        # As it is on the screen, not as it was written
        skip, join, cells = parse(SOURCED.sub('', row))
        if skip:
            continue
        if join is None or not lines:
            lines.append([])
        else:
            lines[-1].append((0, join, None))
        lines[-1] += [(column, char, (n, x, x + w) if w else None) for x, w, char, column in cells]
    text, spots = [], []
    for line in lines:
        for _, chars, spot in (*sorted(line, key=lambda c: c[0]), (0, ' ', None)):
            for char in chars.lower():
                if not char.isspace():
                    text.append(char)
                    spots.append(spot)
                elif text and text[-1] != ' ':
                    text.append(' ')
                    spots.append(spot)
    out = []
    for m in re.finditer(re.escape(words), ''.join(text)):
        reach = {}
        for n, low, high in filter(None, spots[m.start():m.end()]):
            was = reach.get(n, (low, high))
            reach[n] = min(was[0], low), max(was[1], high)
        out.append([(n, *ends) for n, ends in sorted(reach.items())])
    return [o for o in out if o]


class Seek:
    def setup_seek(self):
        self.seek, self.sought_last = None, ''
        self.no_fetching = False  # what is searched is not asked of T3

    # beginning and ending

    def begin_seek(self, words=None):
        """words: with the line to type them in, None for the messages alone"""
        self.seek = dict(
            bar=words is not None, editor=Editor(words or ''), kept=None,
            key=None, marks={}, todo=[], at=None, stand=None, run='', run_at=0)
        self.from_here()

    def from_here(self):
        """Where esc goes back to, and a search begins"""
        body = self.body or {}
        rows = body.get('rows') if body.get('view', '').startswith('chat') else None
        self.seek.update(origin=(self.top, self.follow), sight=rows or [],
                         anchor=rows[-1] if rows else None)

    def at_origin(self):
        top, follow = self.seek['origin']
        return self.follow == follow and (follow or self.top == top)

    def to_origin(self):
        if not self.at_origin():
            self.top, self.follow = self.seek['origin']
            self.unseen, self.page_top, self.body = 0 if self.follow else self.unseen, None, None

    def seek_command(self, text):
        if not self.thread.loaded:
            self.say('Once the thread is open')
            return
        self.editor.set('')
        self.begin_seek(' '.join(text.split()[1:]))

    def end_seek(self):
        """Where he is now stays in sight"""
        self.sought_last = self.seek['editor'].text or self.sought_last
        self.seek = None

    def seek_box(self, w):
        e, lead = self.seek['editor'], ' Find '
        count = f' {self.seek_count()} ' if e.text else ''
        text, start, room = flat(e.text), 0, max(1, w - width(lead + count) - 1)
        while width(text[start:e.at]) >= room:
            start += 1
        said = fit(text[start:], room) if text else ''
        hint = 'in this talk' + ' · up: the last one' * bool(self.sought_last)
        hint = '' if text else fit(hint, room)
        gap = ' ' * max(room - width(said + hint) + 1, 0)
        return ([f'{MAUVE}{lead}{RESET}{said}{FAINT}{hint}{gap}{DIM}{count}{RESET}'],
                (0, width(lead + text[start:e.at])))

    def seek_count(self):
        s, done = self.seek, not self.seek['todo'] and self.seek['key']
        places = self.places_found()
        if not places:
            return 'nothing found' if done else 'searching…'
        n = f'{places.index(s["at"]) + 1} of ' if done and s['at'] in places else ''
        return f'{n}{len(places)}' + '…' * (not done)

    def seek_words(self, w):
        s = self.seek
        if self.notice and time.time() < self.notice_until:
            return f' {YELLOW}{fit(clean(self.notice), w - 2)}{RESET}'
        text = 'enter keeps this place · up older, down newer · esc back to where you were' \
            if s['bar'] else 'N older, n newer · { } your messages · / find · esc ends' \
            if s['editor'].text else '{ older, } newer of your messages · / find · esc ends'
        if not s['bar'] and s['editor'].text:
            text = f'{self.seek_count()} · {text}'
        return f' {DIM}{fit(text, w - 2)}{RESET}'

    # keys

    def seek_key(self, kind, value):
        """False for a key that is not its own: that ends it and goes where it always goes"""
        s = self.seek
        if kind == 'key' and value in ('m-up', 'm-down') and self.thread and self.thread.loaded:
            self.leap(-1 if value == 'm-up' else 1)
            return True
        if not s:
            return False
        if self.seek_scroll(kind, value):
            return True
        if s['bar']:
            self.seek_typed(kind, value)
            return True
        now, run = time.monotonic(), ''
        if now - s['run_at'] < TYPING:
            run = s['run']
        own = 'nN{}/' if s['editor'].text.strip() else '{}/'
        if kind == 'text' and len(set(value)) == 1 and value[0] in own:
            s['run'] = run + value
            if value[0] == '/':
                s.update(bar=True, kept=(s['editor'], s['at']), editor=Editor(value[1:]), at=None,
                         run='')
                self.from_here()
                return True
            for _ in value:
                if value[0] in 'nN':
                    self.next_found(-1 if value[0] == 'N' else 1)
                else:
                    self.leap(-1 if value[0] == '{' else 1)
            s['run_at'] = time.monotonic()  # after a search that took long
            return True
        if kind == 'key' and value in ('enter', 'tab'):
            return True  # one meant for the search must not send what is in the box
        if kind == 'key' and value == 'c-o':
            return False
        self.end_seek()
        if kind == 'key' and value in ('esc', 'c-c'):
            return True
        if kind in ('text', 'paste'):
            if self.focus and not self.focus['sent']:
                # Not an answer to a question he was not looking at
                self.waved, self.focus = self.focus['id'], None
            if kind == 'text' and self.editor.mode in ('', 'INSERT'):
                self.editor.insert(run)
        return False

    def seek_scroll(self, kind, value):
        """Scrolling, which in the box would be done only while it is empty"""
        page, bar = max(self.size[0] // 2, 1), self.seek['bar']
        if kind == 'wheel':
            self.scroll(3 * value)
        elif kind != 'key':
            return False
        elif value in ('pgup', 'pgdn'):
            self.scroll(page if value == 'pgdn' else -page)
        elif bar:
            return False
        elif value in ('up', 'down'):
            self.scroll(1 if value == 'down' else -1)
        elif value in ('c-u', 'c-d'):
            self.scroll(page if value == 'c-d' else -page)
        elif value in ('c-b', 'c-f'):
            page = max((self.body or {}).get('height', page) - 1, 1)
            self.scroll(page if value == 'c-f' else -page)
        elif value in ('home', 'end'):
            self.follow, self.top = value == 'end', (0, 0)
            self.unseen, self.page_top, self.scrolled = 0, None, True
        else:
            return False
        self.body = None  # till it is drawn, nothing is known to be in sight
        return True

    def seek_typed(self, kind, value):
        s = self.seek
        e, before = s['editor'], s['editor'].text
        if kind in ('text', 'paste'):
            e.insert(flat(value))
        elif value in ('esc', 'c-c'):
            self.sought_last = e.text or self.sought_last
            self.to_origin()
            if s['kept']:
                s.update(bar=False, editor=s['kept'][0], at=s['kept'][1])
            else:
                self.seek = None
            return
        elif value == 'enter':
            if not e.text.strip():
                self.seek = None
            elif self.seek_some(lambda: s['at'], AT_ONCE) or s['todo']:
                s['bar'], self.sought_last = False, e.text
            # Nothing found: the words stay, to be changed
        elif value in ('up', 'down'):
            if e.text:
                self.next_found(1 if value == 'down' else -1)
            elif value == 'up':
                e.set(self.sought_last)
        elif kind == 'key' and value != 'tab':
            e.key(value)
        if e.text != before:
            # Each search is from where it began, or a letter more would run on through the talk
            s['at'] = None
            self.to_origin()

    # searching

    def mind_seek(self):
        """From the loop, a little at a time"""
        s = self.seek
        if s and self.thread and self.thread.loaded and self.seek_more(SLICE):
            # At once again, after the keyboard
            self.post(('more', lambda _: None, None))

    def seek_more(self, seconds, step=-1):
        """Goes on through the talk, one way before the other. True while there is some left"""
        s, items, limit = self.seek, self.shown_items, self.size[1] - self.inset
        words = s['editor'].text
        if not words.strip():
            s.update(key=None, marks={}, todo=[], at=None)
            return False
        key = words, limit, self.expanded, frozenset(self.turned)
        if key != s['key']:
            s.update(key=key, marks={})
            self.dirty = True
        marks, end = s['marks'], time.monotonic() + seconds
        left = [i for i, item in enumerate(items) if marks.get(item['id'], (None,))[0] is not item]
        # From one place on both ways, so what was searched has no gaps: the next one is the next
        first = self.locate(items, (s['at'][0], 0))[0] if s['at'] else self.anchor_at(items)[0]
        up, down = [i for i in reversed(left) if i <= first], [i for i in left if i > first]
        left = down + up if step > 0 else up + down
        n = 0
        for n, i in enumerate(left, 1):
            was = marks.get(items[i]['id'], (None, None, None))[2]
            self.dirty |= self.found_in(items, i) != was
            if s['at'] is None and self.first_found(items, i) or time.monotonic() > end:
                break
        s['todo'] = left[n:]
        if s['at'] is None and not s['todo'] and n:
            # None above. Those of the row he was at come last
            for i in range(self.anchor_at(items)[0], len(items)):
                if self.found_in(items, i):
                    self.show_found(items[i]['id'], 0)
                    break
        return bool(s['todo'])

    def anchor_at(self, items):
        """(item, row) at the bottom of the screen when it began"""
        if not self.seek['anchor'] or not items:
            return len(items) - 1, 10**6
        return self.locate(items, self.seek['anchor'])

    def first_found(self, items, i):
        first, row = self.anchor_at(items)
        if i > first:
            return False  # which of those is first is known only at the end
        found = self.found_in(items, i)
        k = next((k for k in reversed(range(len(found)))
                  if i < first or found[k][0][0] <= row), None)
        if k is None:
            return False
        self.show_found(items[i]['id'], k)
        return True

    def found_in(self, items, i):
        """The matches in one item, looked for again only when it is drawn anew"""
        item, marks = items[i], self.seek['marks']
        self.no_fetching = True  # or ctrl-o would have all the output of the talk sent
        try:
            rows = self.lines(items, i, self.size[1] - self.inset)
        finally:
            self.no_fetching = False
        had = marks.get(item['id'])
        if had and had[0] is item and had[1] is rows:
            return had[2]
        found = spans(rows, self.seek['editor'].text)
        marks[item['id']] = item, rows, found
        return found

    def places_found(self):
        marks = self.seek['marks']
        return [(item['id'], k) for item in self.shown_items if item['id'] in marks
                for k in range(len(marks[item['id']][2]))]

    def seek_some(self, enough, seconds, step=-1):
        """Searches on until that is true, or for so long"""
        end = time.monotonic() + seconds
        while self.seek_more(SLICE, step) and not enough() and time.monotonic() < end:
            pass
        return enough()

    def next_found(self, step):
        s = self.seek
        if not s['editor'].text.strip():
            self.say('/ and some words first', 3)
            return
        self.seek_some(lambda: s['at'], AT_ONCE)
        if not s['at']:
            self.say('Still searching' if s['todo'] else 'Nothing found', 3)
            return

        def beside():
            places = self.places_found()
            if s['at'] not in places and s['todo']:
                return None
            # An item that is written to may have lost some
            at = places.index(s['at']) if s['at'] in places else \
                next((i for i, p in enumerate(places) if p[0] == s['at'][0]), 0)
            return places[at + step] if places and 0 <= at + step < len(places) else None
        to = self.seek_some(beside, AT_ONCE, step)
        if not to and s['todo']:
            self.say('Still searching', 3)
            return
        places = self.places_found()
        if not places:
            s['at'] = None
            return
        if not to:
            to = places[0 if step > 0 else -1]
            self.say('From the start again' if step > 0 else 'From the end again', 3)
        self.show_found(*to)

    def show_found(self, name, k):
        """Only moves when it is not in sight"""
        s = self.seek
        s['at'] = name, k
        row = s['marks'][name][2][k][0][0]
        if (name, row) in (s['sight'] if self.at_origin() else (self.body or {}).get('rows', ())):
            self.follow = False
            return
        self.stand_at(name, row)
        self.scroll(-(self.size[0] // 3))
        self.scrolled = False  # or the end would be followed, if it is in sight

    def stand_at(self, name, row):
        self.top, self.follow, self.body = (name, row), False, None
        self.page_top, self.scrolled = None, False

    # his own messages

    def leap(self, step):
        """To the one before or after what is at the top of the screen"""
        items, limit = self.shown_items, self.size[1] - self.inset
        own = [i for i, item in enumerate(items)
               if item['type'] == 'user_message' and not from_agent(item)]
        if not own:
            self.say('Nothing was sent here yet')
            return
        s = self.seek
        if self.follow and step > 0:
            self.say('This is the end', 3)
            return
        here = self.locate(items, self.top if s and self.top == s['stand'] else
                           self.page_top or self.top)

        def start(i):
            rows = self.lines(items, i, limit)
            return next((n for n, row in enumerate(rows) if ANSI.sub('', row).strip()), 0)

        def beyond(i):
            return (i - here[0] or start(i) - here[1]) * step > 0
        to = next(filter(beyond, reversed(own) if step < 0 else own), None)
        if not s:
            self.begin_seek()
            s = self.seek
        s['bar'] = False
        if to is not None:
            self.stand_at(items[to]['id'], start(to))
            s['stand'] = self.top
        elif step < 0:
            self.say('Your first message here', 3)
        else:
            self.follow, self.unseen, self.page_top, self.body = True, 0, None, None

    # drawing

    def lit(self, rows):
        """The rows of the screen with what was found marked in them"""
        s, body = self.seek, self.body
        if not s or not s['key'] or not body or not body['view'].startswith('chat'):
            return rows
        if self.at_origin():
            s['sight'] = body['rows']
        items, seen, out = self.shown_items, {}, list(rows)
        shown = {name for name, _ in body['rows']}
        for i, item in enumerate(items):
            if item['id'] in shown:
                seen[item['id']] = self.found_in(items, i)
        for y, (name, n) in enumerate(body['rows'], body['y']):
            for k, found in enumerate(seen.get(name, ())):
                for row, low, high in found:
                    if row == n and y < len(out):
                        look = (HERE, NOT_HERE) if (name, k) == s['at'] else (FOUND, None)
                        out[y] = invert(out[y], low + body['x'], high + body['x'], *look)
        return out
