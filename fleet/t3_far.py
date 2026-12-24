"""The other machine's T3 threads in ctrl-p, below this one's. A part of t3_ui.App.

Which machine is the one line of ~/.config/wezterm/t3-far, and cc-far does all that goes there.
What it lists is as old as the last look, so the top line says when that did not work."""
import os
import subprocess
import time
from pathlib import Path

from t3_view import (
    BLUE, BOLD, DIM, FAINT, GREEN, PEACH, RED, RESET, TEAL, TEXT, USER_BG, YELLOW, age, clean,
    fit, width)

# Each look is an ssh login there, unless cc-far has its connection up
EVERY, AT_MOST = 15, 240  # s, the wait doubles with each failure
OLD = 60
STATES = {'busy': (YELLOW, '◉'), 'asking': (PEACH, '?'), 'errored': (RED, '!'),
          'idle': (GREEN, '○')}
BIN = Path.home()/'.claude/bin'


def ask(command, *args, seconds=40):
    """What it prints. Its last line is why not"""
    try:
        r = subprocess.run([str(BIN/command), *args], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=seconds)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(f'no answer from {command}') from None
    if r.returncode:
        why = clean(r.stderr).strip().split('\n')[-1]
        raise ValueError(why.removeprefix(f'{command}: ') or f'{command} failed')
    return r.stdout


def listed(text, name):
    """The rows of cc-t3 list. A login shell may have printed something of its own"""
    out = []
    for line in text.splitlines():
        cells = line.split('\t')
        if len(cells) > 6 and cells[6].isdigit():  # a newer machine may tell more
            tid, _, title, state, _, cwd, at = cells[:7]
            out.append(dict(id=f'{name}!{tid}', far=name, thread=tid, title=clean(title),
                            state=clean(state), where=clean(Path(cwd).name), at=int(at)))
    return out


class Far:
    def setup_far(self):
        self.far, self.far_rows, self.far_seen = '', [], 0
        self.far_next, self.far_fails, self.far_why = 0, 0, ''
        self.far_asking = self.far_opening = self.far_shown = False

    def mind_far(self, now):
        """Only while ctrl-p is open, and at once when it opens"""
        opened, self.far_shown = self.picker and not self.far_shown, self.picker
        if not self.picker or self.demo or self.far_asking:
            return
        if opened:
            try:
                words = (Path.home()/'.config/wezterm/t3-far').read_text().split()
            except (OSError, ValueError):
                words = []
            if len(words) < 2 or clean(words[0]) != self.far:
                self.setup_far()
                self.far, self.far_shown = clean(words[0]) if len(words) > 1 else '', True
            self.far_next = min(self.far_next, now + EVERY)
        if not self.far or now < self.far_next:
            return
        self.far_asking, name = True, self.far

        def done(got):
            self.far_asking = False
            self.far_fails = self.far_fails + 1 if isinstance(got, Exception) else 0
            self.far_next = time.monotonic() + min(EVERY * 2 ** self.far_fails, AT_MOST)
            if self.far_fails:
                self.far_why = str(got)
            else:
                self.far_rows, self.far_seen = got, time.time()
        self.apart(lambda: listed(ask('cc-far', 'list'), name), done)

    def far_fresh(self):
        return not self.far_fails and time.time() - self.far_seen < OLD

    def far_matches(self, words):
        """Below this machine's: a list that comes in late moves nothing under the cursor"""
        rows = self.far_rows
        for word in words.lower().split():
            rows = [r for r in rows if word.removeprefix('@') in ' '.join((
                f"{r['title']}@{r['far']}", r['where'], r['thread'], 't3:' + r['thread'][-6:],
                r['state'] * self.far_fresh())).lower()]
        return rows

    def far_note(self, room):
        """For the top line: how many it has, or why they are old or not there"""
        if not self.far:
            return ''
        since = age(self.far_seen).replace('now', 'a moment')
        old = f'list {since} old' if since else ''
        if self.far_fails:
            word = f'{self.far} not reached' + (f' · {old}' if old else f': {self.far_why}')
        elif not self.far_seen:
            word = f'asking {self.far}…'
        else:
            word = f'{self.far} {len(self.far_rows)}' + f' · {old}' * (not self.far_fresh())
        colour = DIM if not self.far_fails and (self.far_fresh() or not self.far_seen) else YELLOW
        return f'  {colour}{fit(word, room - 2)}{RESET}' if room > 6 else ''

    def far_row(self, t, size, selected, detailed=False):
        # A state from an old list would be a guess
        colour, icon = STATES.get(t['state'], (DIM, '·')) if self.far_fresh() else (FAINT, '·')
        detail = ''
        if detailed:
            word = t['state'] if self.far_fresh() else ''
            detail = f"  {DIM}{fit(t['where'], 15)}  {colour}{fit(word, 7)}"
        if size - width(detail) >= 36:
            detail = f"  {BLUE}t3:{t['thread'][-6:]}" + detail
        side = f"{detail} {FAINT}{age(t['at']):>4} "
        at = '@' + t['far']
        title = clean(t['title'])
        room = size - 5 - width(side) - width(at)
        title = title if width(title) <= room else fit(title, max(room, 1))
        row = (f'{USER_BG if selected else ""}{self.accent() if self.thread else BLUE}'
               f'{"▎" if selected else " "} {colour}{icon} '
               f'{BOLD + TEXT if selected else DIM}{title}{TEAL}{at}')
        return row + ' ' * max(0, size - width(row + side)) + side + RESET

    def open_far(self, row):
        """In a tab of its own, or how to"""
        name = f"{row['title']}@{row['far']}"
        if not os.getenv('WEZTERM_PANE'):
            self.say('Not in WezTerm, so no tab. In a shell: '
                     f"cc-far show t3:{row['thread'][-6:]}", 60)
            return
        if self.far_opening:
            return
        self.far_opening = True
        self.say(f'Opening {name} in a tab…', 60)

        def run():
            pane = ask('cc-far', 'open', row['thread']).split()[-1:]
            ask('wzcli', 'activate-pane', '--pane-id', *pane)

        def done(result):
            self.far_opening = False
            if isinstance(result, Exception):
                self.say(f'{name} not opened: {result}', 30)
                return
            self.say(f'{name} is in a tab of its own')
            self.picker = self.picker and not self.thread
        self.apart(run, done)
