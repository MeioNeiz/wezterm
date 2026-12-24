"""Subagents: what they do, who asks, and one opened to read. A part of t3_ui.App.

Each is a thread of its own in T3, Claude's own Agent as much as one of T3's delegate_task. The
list of threads, which the window has anyway, says how each stands and whether it asks, and its
row in the parent what it does. So none is subscribed to before it is opened.

One of delegate_task asks on its own thread only, with nothing in its parent's. A native one's
question is its parent's. What either is told comes from the parent, so here they are only read,
and a question is answered."""
from t3_view import (
    BLUE, DIM, MAUVE, OPEN, PEACH, RESET, UNLINK, awaits, busy, clean, flow, fold, is_subagent,
    keep, shell_state, trim, width)

FINISHED = 5  # of these in ctrl-p before anything is typed


class Subagents:
    def subagent(self):
        """The open thread's row if it is one, else None"""
        t = self.thread and (self.shell.threads.get(self.thread.id) or self.thread.thread)
        return t if t and is_subagent(t) else None

    def works_for(self):
        """(the id, the name) of the thread the open one works for"""
        tid = self.subagent()['lineage'].get('parentThreadId')
        title = clean((self.shell.threads.get(tid) or {}).get('title'))
        return tid, '@' + fold(title) if title else 'its parent'

    def its_top(self):
        """The row of the thread all of it is for, None unless a subagent is open"""
        return self.subagent() and self.shell.threads.get(self.shell.top(self.thread.id))

    def show_pane(self):
        """With its parent off the list the pane stays as it was"""
        top = self.its_top()
        if top or not self.subagent():
            self.pane_link.show(self.thread, top)

    def for_its_parent(self):
        """Whether the question in front waits for the parent agent. Tab answers it all the same"""
        row = self.subagent()
        asks = row and self.ask()
        return bool(asks) and asks[0]['kind'] == 'user_input' and not awaits(row)

    def only_reads(self):
        """Whether nothing is sent or changed from here, and says so"""
        if self.subagent():
            self.say(f'Only to read: {self.works_for()[1]} gives it its work · ctrl-g goes there')
        return bool(self.subagent())

    def standing(self):
        """The open thread's state. A native subagent has no turns, only its row says"""
        row, own = self.shell.threads.get(self.thread.id) or {}, self.thread.state()
        return own if own == 'asking' else 'asking' if self.thread.id in self.shell.askers() else \
            shell_state(row) if self.subagent() else own

    # who works

    def at_work(self):
        """Those under this thread, who asks first and else as they began. In a subagent also
        whoever else of its family waits for an answer, the parent too"""
        me, top = self.thread.id, self.shell.top(self.thread.id)
        rows = [t for t in self.shell.rows(under=me) if busy(t)]
        if top != me:
            own = {t['id'] for t in rows} | {me}
            rows += [t for t in (self.shell.threads.get(top), *self.shell.rows(under=top))
                     if t and t['id'] not in own and self.asks_you(t)]
        return sorted(rows, key=lambda t: (not self.asks_you(t), t.get('createdAt') or ''))

    @staticmethod
    def asks_you(t):
        return awaits(t) if is_subagent(t) else shell_state(t) == 'asking'

    def doing(self, row, item):
        """T3 passes a native one's progress on. Of the others it has what they said last"""
        asks = row.get('pendingRuntimeRequest')
        if asks:
            return 'asks' if not is_subagent(row) else 'asks its parent' if not awaits(row) else \
                'asks you' if asks['kind'] == 'user_input' else 'asks for permission'
        said = row.get('latestVisibleMessage') or {}
        return flow(clean(item.get('progress') or said.get('role') == 'assistant' and
                          said.get('text') or ''))

    def followed(self, item):
        """Its row with what it does now. One that is done keeps its own"""
        row = item['type'] == 'subagent' and self.shell.threads.get(item.get('childThreadId'))
        if not row or not busy(row):
            return item
        return dict(item, now=self.doing(row, item), asks=awaits(row))

    def subagent_row(self, w):
        """Over the box while any work"""
        rows = self.at_work()
        if not rows:
            return []
        asks = self.asks_you(rows[0])
        many = sum(map(is_subagent, rows))
        many = f"{many}{' subagents' * (w >= 40)} · " if many > 1 else ''
        items = {i.get('childThreadId'): i for i in self.thread.turnItems.values()
                 if i['type'] == 'subagent'}
        out, room = f'{PEACH}? {many}' if asks else f'{MAUVE}◌{RESET} {DIM}{many}', w - 3
        room -= width(many)
        for i, t in enumerate(rows):
            if i and room < 8:
                break
            out += ' · ' * bool(i)
            name, does = flow(clean(t.get('title'))), self.doing(t, items.get(t['id'], {}))
            name = trim(name, max(room // 2, 8) if does else room)
            mine = self.asks_you(t)
            text = trim(name + (' ' if mine else ': ') * bool(does) + does, room)
            out += (PEACH if mine else RESET + DIM) + OPEN % keep(t['id']) + text + UNLINK
            room -= width(text) + 3
        hint = ' · click it, or ctrl-p'
        return [out + (f'{DIM}{hint}' if asks and room >= width(hint) else '') + RESET]

    # in ctrl-p

    def family(self, words=''):
        """The subagents of the open thread, or of the one it works for, below that one"""
        if not self.thread:
            return []
        rows = self.shell.rows(words, self.shell.top(self.thread.id))
        work = [t for t in rows if busy(t)]
        rest = [t for t in rows if not busy(t)]
        return sorted(work, key=lambda t: (not awaits(t), t.get('createdAt') or '')) + \
            rest[:None if words.strip() else FINISHED]

    def with_family(self, rows, words):
        top = self.thread and self.shell.top(self.thread.id)
        at = next((i for i, t in enumerate(rows) if t['id'] == top), len(rows) - 1)
        return rows[:at + 1] + self.family(words) + rows[at + 1:]

    def back_to(self):
        """Where ctrl-g goes from a subagent, None in any other thread"""
        return self.works_for()[0] if self.subagent() else None

    def subagent_title(self):
        t = self.subagent()
        return f'{flow(clean(t.get("title")))}{RESET}{DIM} · subagent of ' \
            f'{BLUE}{self.works_for()[1]}'
