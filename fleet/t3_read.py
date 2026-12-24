"""Text higher than its window: a permission, which can be allowed only once all of it has been
on the screen, and the shortcuts. A part of t3_ui.App"""
import re
import time

from t3_select import parse
from t3_view import (
    ANSI, ASIDE, BOLD, ENDASIDE, FAINT, RESET, SKIP, YELLOW, fit, markdown)

DECORATION = re.compile(re.escape(ASIDE) + '.*?' + re.escape(ENDASIDE))
MARKS = re.compile('\x1b\\[900[69]')
REFUSALS = 'decline', 'cancel'
UNREAD = 'Nothing allowed yet · pgdn reads on'
STEPS = {'up': -1, 'down': 1}


def letters(row):
    """How much text a drawn row holds, whatever its width: no blanks or decoration, and what
    an ellipsis hides counts"""
    if SKIP in row:
        return 0
    text = ''.join(char for _, _, char, _ in parse(row)[2]) if MARKS.search(row) else \
        ANSI.sub('', DECORATION.sub('', row))
    return len(''.join(text.split()))


def row_after(sizes, passed):
    """The row with the text that comes after that much of it. sizes: the letters of each"""
    i = 0
    for i, size in enumerate(sizes):
        passed -= size
        if passed < 0:
            break
    return i


class Reading:
    def setup_reading(self):
        self.help_top = self.help_at = 0
        # What is drawn of a question: which one, its text above that, down to its end, in all
        self.part = None
        self.had = None, 0, 0  # which one, how much of it has been on the screen, in all
        self.ask_place = None  # (width, the text above the first row)
        self.sizes = None, []  # of its rows, and what they are for: every frame asks
        self.choice_whole = True

    # a question

    def part_of(self, words, space, w, which, permission):
        """The rows there is room for. pgup and pgdn, or the wheel, bring the rest"""
        if self.sizes[0] != (which, w, len(words)):
            self.sizes = (which, w, len(words)), [letters(row) for row in words]
        sizes = self.sizes[1]
        if self.ask_place and self.ask_place[0] != w:
            self.ask_top = row_after(sizes, self.ask_place[1])
        page = len(words)
        if page > space:
            self.ask_page = page = max(space - 1, 1)
        if permission and self.had[0] == which and self.had[1] < self.had[2]:
            # Two keys read together must not skip a page unseen
            self.ask_top = min(self.ask_top, row_after(sizes, self.had[1]))
        top = self.ask_top = max(0, min(self.ask_top, len(words) - page))
        self.ask_place = w, sum(sizes[:top])
        self.part = which, sum(sizes[:top]), sum(sizes[:top + page]), sum(sizes)
        if page == len(words):
            return words
        more = 'pgdn for more, then you can allow it' \
            if permission and self.unread(which, self.once_shown()) else 'pgup pgdn'
        at = f'lines {top + 1} to {top + page} of {len(words)} · {more}'
        return [*words[top:top + page], f'{SKIP}  {YELLOW}{fit(at, w - 2)}{RESET}'][:space]

    def once_shown(self):
        """`had`, when what is drawn now has reached the screen"""
        if not self.part:
            return self.had
        which, start, end, whole = self.part
        seen = self.had[1] if self.had[0] == which else 0
        return which, max(seen, end) if start <= seen else seen, whole

    def was_drawn(self):
        had, self.had = self.had, self.once_shown()
        if had != self.had:
            # The rows just drawn speak of what was unread before them
            self.dirty = True
            if self.notice == UNREAD and not self.unread(self.had[0]):
                self.notice = ''

    def unread(self, which, had=None):
        name, seen, whole = had or self.had
        return name != which or seen < whole

    def unread_choice(self, q, value, had=None):
        """Whether this would allow what has not all been on the screen"""
        return q['id'] is None and value not in REFUSALS and \
            self.unread((self.focus['id'], q['question']), had)

    # the shortcuts

    def front_box(self):
        """The message box, when that is where a letter goes"""
        p = self.panel
        if p:
            return p['text'] if p['kind'] == 'new' and not p['field'] else None
        if self.thread and not (self.focus or self.posting or self.picker or self.search or
                                self.seek and self.seek['bar'] or
                                self.show_mail or self.review or self.addressing is not None):
            return self.editor

    def help_key(self, kind, value):
        """True when the key was theirs: it opens them, moves in them or ends them"""
        e = self.front_box()
        types = kind == 'text' and e and e.mode in ('', 'INSERT')
        if not self.help:
            # As a key it comes from vim's NORMAL, where it is no letter
            if value != '?' or not e or kind != 'key' and (e.text or not types):
                return False
            self.help, self.help_at = True, time.monotonic() if types else 0
            return True
        if kind == 'wheel' or kind == 'key' and value in ('up', 'down', 'pgup', 'pgdn'):
            page = max(self.size[0] - 2, 1)
            self.help_top += 3 * value if kind == 'wheel' else STEPS.get(value) or \
                (page if value == 'pgdn' else -page)
            return True
        early = time.monotonic() - self.help_at < 1
        self.help, self.help_top, self.help_at = False, 0, 0
        if not types or value in (' ', '?'):
            return True
        # A message after all, maybe one that starts with a question mark
        if early and not e.text:
            e.insert('?')
        return False

    def help_frame(self, h, w, text):
        rows = [f' {BOLD}cc-t3-ui{RESET}', '', *(' ' + r for r in markdown(text, w - 2))]
        page = max(h - 1, 1)
        top = self.help_top = max(0, min(self.help_top, len(rows) - page))
        at = f'lines {top + 1} to {top + page} of {len(rows)} · pgup pgdn · ' \
            if len(rows) > page else ''
        return [*rows[top:top + page], f' {FAINT}{fit(at + "any key goes back", w - 2)}{RESET}']
