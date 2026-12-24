"""Subagents: what they do, who asks, and one opened to read. A part of t3_ui.App.

Each is a thread of its own in T3, Claude's own Agent as much as one of T3's delegate_task. The
list of threads, which the window has anyway, says how each stands and whether it asks, and its
row in the parent what it does. So none is subscribed to before it is opened.

One of delegate_task asks on its own thread only, with nothing in its parent's. A native one's
question is its parent's. What either is told comes from the parent, so here they are only read,
and a question is answered. One can be stopped by itself."""
import time

from t3_client import T3Error, wait_until
from t3_setup import SURE
from t3_view import (
    ACTIVE, BLUE, DIM, MAUVE, OPEN, PEACH, RESET, UNLINK, awaits, busy, clean, flow, fold,
    is_subagent, keep, shell_state, trim, width)

WORKS = 'pending', 'running', 'waiting'
FINISHED = 5  # of these in ctrl-p before anything is typed


class Subagents:
    ending_one, end_asked = False, (None, 0)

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

    # stopping it

    def at_it(self):
        row = self.shell.threads.get(self.thread.id)
        return bool(row and busy(row) or self.thread.active())

    def of_codex(self):
        """Codex's own, which T3 refuses to stop. One of delegate_task it can"""
        return self.subagent().get('creationSource') == 'provider' and \
            self.thread.driver() == 'codex'

    def can_stop(self):
        return self.at_it() and not self.of_codex()

    def stop_subagent(self):
        """Esc in it: asked about first, as it ends work that its agent waits for"""
        tid, now = self.thread.id, time.monotonic()
        if self.ending_one or not self.at_it():
            self.only_reads()
            return
        if self.of_codex():
            self.say(f"T3 cannot stop one of Codex's own · esc in {self.works_for()[1]} "
                     'stops it with its turn', 6)
            return
        asked, until = self.end_asked
        if asked != tid or now > until:
            self.end_asked, self.sure_at = (tid, now + 4), now + SURE
            self.say(f'esc again stops this subagent · {self.works_for()[1]} goes on', 4)
            return
        if not self.sure():
            return
        parent, name = self.works_for()
        run, self.end_asked, self.ending_one = self.thread.active(), (None, 0), True
        self.say('Stopping it…', 20)

        def done(result):
            self.ending_one = False
            self.say(f'Not stopped: {result}' if isinstance(result, Exception) else
                     f'Stopped · {name} is told' if result else
                     'T3 said yes, but it still works', 12)
        self.apart(lambda: self.end_one(tid, parent, run), done)

    def end_one(self, tid, parent, run):
        """Whether it has ended. T3 says yes to `subagent.stop` for one of its own too, and does
        nothing: that one has a turn to stop, and Claude's has none"""
        def row():
            now = self.client.projection(parent)['projection']
            return next((dict(r, id=r.get('subagentId') or r['id'])
                         for r in [*(now.get('subagents') or []), *reversed(now['turnItems'])]
                         if r.get('childThreadId') == tid), None)
        if run:
            self.client.command('run.interrupt', threadId=tid, runId=run['id'],
                                reason='Stopped by the user in the terminal')
        else:
            found = row()
            if not found:
                raise T3Error('its agent has no such subagent')
            self.client.command('subagent.stop', threadId=parent, runId=found['runId'],
                                subagentId=found['id'])

        def status():
            # A long thread's projection leaves old rows out, so its own turn is asked
            if not run:
                return (row() or {}).get('status')
            own = self.client.projection(tid)['projection'].get('runs') or []
            return next((r['status'] for r in own if r['id'] == run['id']), None)
        return wait_until(lambda: status() not in (None, *WORKS, *ACTIVE), 6, .3)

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
