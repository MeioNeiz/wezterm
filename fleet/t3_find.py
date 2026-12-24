"""What ctrl-p finds besides the threads T3 lists: archived ones by their title, and threads by
what was said in them. A part of t3_ui.App.

Opening an archived thread only reads. T3 shows it like any other and takes no message for it
until it is out of the archive, so the first enter there asks."""
import json
import time
from pathlib import Path

from t3_client import T3Error, Uncertain, Unsent, new_id
from t3_view import (
    BLUE, BOLD, DIM, FAINT, RESET, Shell, TEXT, USER_BG, age, clean, epoch, fit, fold, width)

PAUSE = .15  # s after the last key
LETTERS = 3  # T3 finds no words shorter than this
PATIENCE = 5  # s, as the lists of the box wait for the same worker
NO_ANSWER = 'T3 did not answer the search · any key asks again'


def handovers(home=None):
    """{thread: (the thread, the name) that went on with its work}"""
    out = {}
    for path in (Path(home or Path.home())/'.codex/fleet/transfers').glob('*'):
        try:
            e = json.loads(path.read_text())
            if e['state'] == 'accepted' and path.name in (e.get('threads') or {}):
                out[e['threads'][path.name]] = e['thread'], e['names'][path.name]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return out


def excerpt(text, words, room):
    """As much as fits, with the first of the words in it"""
    text = ' '.join(clean(text).split())
    low = text.lower()
    at = min((i for i in map(low.find, words.lower().split()) if i >= 0), default=0)
    if width(text) > room and at > room // 2:
        text = '…' + text[at - room // 3:]
    return fit(text, room)


class Find:
    def setup_find(self):
        self.archive, self.archive_asked, self.heirs = Shell(), False, {}
        self.quotes = '', []  # the words T3 was asked for, and where they were said
        self.typed_at, self.finding = ('', 0), False
        self.no_answer = False  # to one of the two, which is not a T3 that does not know it
        self.marked = None  # the id of the row he has moved to
        self.missed = None  # the thread this window was started for, if T3 does not list it
        self.clash = ''  # the name of an archived thread, if another agent has it by now

    # the rows

    def sought(self):
        """The words as T3 is asked for them, '' while there is nothing to ask"""
        words = [w.removeprefix('@') for w in self.filter.text.split()]
        return ' '.join(words)[:200] if any(len(w) >= LETTERS for w in words) else ''

    def further(self):
        """Always below the listed ones: nothing may move under the cursor when an answer comes"""
        words, listed = self.filter.text, self.shell.threads
        if not words.strip():
            return []
        old = sorted((t for t in self.archive.rows(words)
                      if t['id'] not in listed and t.get('itemCount', 1)),
                     key=lambda t: t.get('latestUserMessageAt') or '', reverse=True)
        asked, quotes = self.quotes
        if not quotes or asked != self.sought():
            return old
        titled = {t['id'] for t in self.shell.rows(words)}
        rest = {t['id']: t for t in self.shell.rows() if t['id'] not in titled}
        return old + [dict(rest[q['threadId']], quote=q) for q in quotes if q['threadId'] in rest]

    def found_row(self, t, size, selected, detailed=False):
        quote, then = t.get('quote'), t.get('latestUserMessageAt') or t.get('updatedAt')
        when = f' {FAINT}{age(epoch(quote.get("messageCreatedAt") if quote else then)):>4} '
        title, room = clean(t.get('title')), size - 4 - width(when)
        if quote:
            title = fit(title, max(room // 3, 12))
            mine = '❯ ' if quote.get('source') == 'user' else ''
            left = room - width(title + mine) - 2
            words = excerpt(quote.get('snippet'), self.quotes[0], left)
            side = f'  {BLUE}{mine}{RESET}{USER_BG if selected else ""}{DIM}{words}' * (left > 0)
        else:
            heir = self.heir(t['id'])
            side = f'handed over to @{heir}' if heir else 'archived'
            if detailed and not heir:
                side = f'{fit(clean(self.archive.project(t)), 15)}  {side}'
            side = f'  {DIM}{fit(side, room // 2)}'
            title = fit(title, room - width(side))
        row = (f'{USER_BG if selected else ""}{self.accent() if self.thread else BLUE}'
               f'{"▎" if selected else " "} {FAINT}{"“" if quote else "▫"} '
               f'{BOLD + TEXT if selected else DIM}{title}')
        gap = ' ' * max(0, size - width(row + side + when))
        return (row + side + RESET + (USER_BG if selected else '') + gap if quote else
                row + gap + side) + when + RESET

    def heir(self, tid):
        """Who has the work of a thread that was handed over. That one may have done so too"""
        name, seen = '', set()
        while tid in self.heirs and tid not in seen:
            seen.add(tid)
            tid, name = self.heirs[tid]
        return fold(clean((self.shell.threads.get(tid) or {}).get('title') or name)) \
            if seen else ''

    def looking(self):
        return bool(self.picker and self.link is True and self.sought() and
                    self.sought() != self.quotes[0])

    def keep_mark(self, rows):
        """On the row he moved to, wherever the others have gone since: an agent that writes sorts
        them anew. False when that row is gone"""
        at = next((i for i, t in enumerate(rows) if t and t['id'] == self.marked), None)
        self.picked = max(0, min(self.picked if at is None else at, len(rows) - 1))
        return not self.marked or at is not None

    # asking T3

    def ask_anew(self):
        if self.no_answer:
            self.no_answer = self.archive_asked = False
            if not self.quotes[1]:  # else the archive did not answer, and these may be marked
                self.quotes = '', []

    def look(self, now):
        """One question at a time. The archive first, or its rows would push down the others"""
        if not self.picker:
            self.archive_asked = self.no_answer = False
            self.quotes, self.marked = ('', []), None
            return
        if self.link is not True:
            self.ask_anew()
        words = self.sought()
        if words != self.typed_at[0]:
            self.typed_at = words, now
        if self.finding or self.link is not True:
            return
        if not self.archive_asked:
            self.archive_asked = self.finding = True
            self.list_do(lambda: (self.client.call('orchestration.getArchivedShellSnapshot', {},
                                                   PATIENCE), handovers()), self.have_archive)
        elif self.looking() and now - self.typed_at[1] >= PAUSE:
            self.finding = True
            self.list_do(lambda: self.client.call('orchestration.searchThreads', {
                'query': words, 'limit': 50}, PATIENCE), lambda got: self.have_quotes(words, got))

    def have_archive(self, got):
        self.finding = False
        if isinstance(got, Exception):
            # One that does not know it: only what it lists
            self.no_answer |= isinstance(got, (Uncertain, Unsent))
            return
        want, self.missed = self.missed, None
        self.archive, self.heirs = Shell(), got[1]
        self.archive.apply({'kind': 'snapshot', 'snapshot': got[0]})
        if want and self.picker and not self.thread and not self.filter.text and not self.marked:
            try:
                self.open(self.archive.find(want)['id'])
            except ValueError:
                pass

    def have_quotes(self, words, got):
        self.finding = False
        if words == self.sought():
            self.no_answer |= isinstance(got, (Uncertain, Unsent))
        self.quotes = words, [] if isinstance(got, Exception) else got['matches']

    # an archived one that is open

    def archived(self):
        return bool(self.thread and self.thread.thread.get('archivedAt'))

    def only_read(self):
        """For its empty box"""
        heir = self.heir(self.thread.id)
        return f'Handed over to @{heir}, only to read' if heir else \
            'Archived · a message goes on in it, and asks first'

    def name_taken(self, title, tid, sid):
        """On the worker: the name if another agent goes by it now"""
        return fold(title) if sid and self.free_name(title, tid, sid) != title else ''

    def asks_first(self):
        """The question about `cold`, short enough to have the name in it"""
        return f"Enter again to {'unarchive and ' * self.back}send" + (
            f"{' · Uses extra quota' * self.costs} · another agent is @{self.clash} now"
            if self.back and self.clash else
            ' · Reloading this chat uses extra quota' * self.costs)

    def unarchive(self, tid, message):
        """On the worker. It starts nothing. T3 does it once, however often this id asks"""
        try:
            self.client.command('thread.unarchive', message.setdefault(
                'unarchive', new_id('cc-t3-ui:')), threadId=tid)
        except T3Error as error:
            if not str(error).endswith('is not archived.'):
                raise
        message['out'] = True
