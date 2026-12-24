"""Going back to before an earlier message, and a fork from there. A part of t3_ui.App.

T3 goes back by whole turns, and nothing undoes it. It is only ever asked for the talk: with
files it puts back the whole folder, and with it what others wrote there."""
import contextlib
import re
import time

import t3_safety
from t3_bang import parted, typed_of, words_of
from t3_accounts import naming
from t3_client import Uncertain, Unsent, new_id
from t3_images import MARK, meant
from t3_setup import SURE
from t3_view import (
    BLUE, BOLD, DIM, FAINT, MAUVE, RESET, TEXT, USER_BG, YELLOW, Thread, age, clean, epoch, fit,
    fold, from_agent, width, wrap)

TWICE = .05, .8  # s between two esc that belong together. A held key repeats faster
QUIET = .12  # s without a third: not held down, nor pressed over and over to stop a turn
PATIENCE = 20  # s for T3 to do it
NO_TURN = ('queued', 'cancelled', 'rolled_back')
STEPS = {'up': -1, 'down': 1, 'pgup': -8, 'pgdn': 8, 'home': -10**6, 'end': 10**6}
RUNS = 'A turn is running: esc stops it'
NEWS = 'Something new was said here meanwhile'


class No(Exception):
    """Nothing was done, and why"""


def newest(t):
    return max((r['ordinal'] for r in t.runs.values()), default=0)


def points(t):
    """The user's messages that began a turn, oldest first. `last` is the turn that would stay,
    `mark` T3's checkpoint after it, None when there is no going back to that"""
    kept = [r for r in t.ordered() if r['status'] not in NO_TURN]
    known = {r['ordinal'] for r in t.runs.values()}
    # One that is `conversationOnly` belongs to a handoff, and T3 refuses it
    marks = {cp.get('appRunOrdinal') or cp['ordinalWithinScope']: cp
             for cp in t.checkpoints.values() if cp.get('status') != 'stale' and
             not cp.get('conversationOnly') and cp.get('scopeId') not in t.repositories}
    said = {i.get('messageId'): i for i in t.items() if i['type'] == 'user_message'}
    out = []
    for last, run in zip([None, *kept], kept):
        item = said.get(run.get('userMessageId'))
        if not item or from_agent(item) or item.get('creationSource') == 'provider':
            continue
        # T3 sends us all turns. Should it ever cut them, the first here is not the first there is
        sure = last or known.issuperset(range(1, run['ordinal']))
        out.append(dict(id=item['messageId'], text=words_of(item.get('text')), run=run, last=last,
                        ran=['!' + r['command'] for r in parted(item.get('text'))[0]],
                        first=bool(sure and not last), at=epoch(run.get('requestedAt')),
                        mark=marks.get(last['ordinal'] if last else 0) if sure else None))
    return out


def busy(t):
    """Why nobody should go back in this thread now, or ''"""
    if t.ended or not t.loaded:
        return t.ended or 'Once the thread is open'
    if t.thread.get('archivedAt'):
        return 'This thread is in the archive, only to read'
    if (t.thread.get('lineage') or {}).get('relationshipToParent') == 'subagent':
        return "This is a subagent's thread, only to read"
    if t.pending():
        return 'It asks something: answer that first'
    if t.left_over():
        return 'The turn you stopped is not quite over: again in a few seconds'
    if t.active():
        return RUNS
    if t.queued():
        return 'Messages wait in the queue: up takes them back, alt-q sends held ones'
    gone = {r['id'] for r in t.runs.values() if r['status'] == 'rolled_back'}
    if any(i['type'] == 'user_message' and i.get('status') == 'pending' and
           i.get('runId') not in gone for i in t.turnItems.values()):
        return 'It has not read your last message yet'
    if t.in_background():
        return 'Something of it still runs in the background'
    return ''


class Rewind:
    def setup_rewind(self):
        self.rewind = None  # the list, while it is open: its rows, which one, whether it asks
        self.going = self.going_in = ''  # what T3 is busy with, and in which thread
        self.last_esc = self.first_esc = self.open_at = 0
        self.brought = 0  # till when an enter was meant for what was in the box before
        self.armed = 0, 0  # the esc before this one if it may be the first of two, s since any

    def not_now(self):
        """busy(), and what only this window knows"""
        if self.demo:
            return 'Not in the demo'
        if self.going or self.link is not True:
            return self.going or 'No connection to T3'
        if self.starting or not self.thread or not self.thread.loaded:
            return 'Once the thread is open'
        if self.stopping or self.stop_next or self.coming():
            return RUNS
        if self.sending or self.lost:
            return 'T3 has not confirmed your last message yet'
        if self.taking or self.untaken or self.stopped:
            return 'Still finding out what became of your last messages'
        return busy(self.thread)

    # esc esc

    def saw(self, kind, value):
        """Every key, whoever takes it: an esc with another use is none of the two"""
        now, esc = time.monotonic(), (kind, value) == ('key', 'esc')
        self.armed = (self.first_esc, now - self.last_esc) if esc and not self.open_at else (0, 0)
        self.first_esc = self.open_at = 0
        if esc:
            self.last_esc = now

    def rests(self):
        """Nothing to stop and nothing written: an esc now is not meant for either"""
        t = self.thread
        return not (self.editor.text or not t or not t.loaded or self.going or self.stopping or
                    self.stop_next or self.coming() or t.left_over() or t.active())

    def vims_esc(self):
        """The one that leaves insert. Two more make the pair, as in Claude Code"""
        if self.rests():
            self.last_esc -= self.armed[1]

    def idle_esc(self):
        """One that nothing else had a use for"""
        (first, gap), now = self.armed, time.monotonic()
        if not self.rests():
            return
        if gap >= TWICE[1]:
            self.first_esc = now
        elif first and gap >= TWICE[0]:
            self.open_at = now + QUIET

    def mind_back(self, now):
        if self.open_at and now >= self.open_at:
            self.open_at, self.dirty = 0, True
            self.open_back()
        elif self.rewind:
            why = self.not_now() or NEWS * (newest(self.thread) != self.rewind['newest'])
            if why:
                self.close_back()
                self.say(why)

    # the list

    def open_back(self):
        why = self.not_now()
        rows = [] if why else points(self.thread)
        if rows:
            # On `now`, where enter does nothing
            self.rewind = dict(rows=rows, at=len(rows), asked=False, newest=newest(self.thread))
        else:
            self.say(why or 'Nothing of yours to go back to here')

    def close_back(self):
        # The next key is drawn with the whole screen, not over the list
        self.rewind, self.box_height, self.dirty = None, 0, True

    def back_key(self, kind, value):
        """False for a key that is not the list's: that ends it and goes where it always goes"""
        b = self.rewind
        if not b or kind == 'wheel':
            return False
        if kind == 'key' and value in STEPS:
            b.update(at=max(0, min(b['at'] + STEPS[value], len(b['rows']))), asked=False)
        elif kind == 'key' and value in ('esc', 'c-c'):
            if self.repeats:
                pass
            elif b['asked']:
                b['asked'] = False
            else:
                self.close_back()
        elif (kind, value) in (('key', 'enter'), ('key', 'tab')):
            row = b['rows'][b['at']] if b['at'] < len(b['rows']) else None
            if value == 'tab':
                if not self.repeats:
                    self.fork(row)
            elif not row:
                self.close_back()
            elif not row['mark']:
                self.say('T3 cannot go back to before that one' +
                         ' · tab forks there' * self.forks(row))
            elif not b['asked']:
                b['asked'], self.sure_at = True, time.monotonic() + SURE
            elif self.sure():
                self.go_before(row)
        else:
            self.close_back()
            return False
        return True

    def lost_with(self, row):
        """The items that go"""
        gone = {r['id'] for r in self.thread.runs.values() if r['ordinal'] >= row['run']['ordinal']}
        return [i for i in self.thread.items() if i.get('runId') in gone]

    def forks(self, row):
        """Whether a turn before it was finished, which is where a fork starts"""
        return bool(row['last']) and any(
            r['status'] == 'completed' and r['ordinal'] <= row['last']['ordinal']
            for r in self.thread.runs.values())

    def back_question(self, row):
        mine = others = theirs = 0
        for i in self.lost_with(row):
            if i['type'] == 'user_message':
                other = from_agent(i)
                others += other
                mine += not other and i.get('creationSource') != 'provider'
            theirs += i['type'] == 'assistant_message' and bool((i.get('text') or '').strip())
        parts = [f'{mine} of your messages' if mine != 1 else '1 message of yours',
                 *[f"{theirs} of the agent's"] * bool(theirs),
                 *[f'{others} from other agents'] * bool(others)]
        go = 'go' if mine + theirs + others != 1 else 'goes'
        other = 'Tab forks there' if self.forks(row) else '/new starts afresh'
        return (f'Enter again goes back for good: {", ".join(parts[:-1])}'
                f'{" and " * bool(parts[1:])}{parts[-1]} {go}. Files stay as they are. '
                f'{other} instead, and nothing goes')

    def back_rows(self, w, h):
        b = self.rewind
        rows, at = b['rows'], b['at']
        hint = 'enter goes back to before a message · tab forks there · esc closes'
        asks = [f' {YELLOW}{row}{RESET}' for row in
                wrap(self.back_question(rows[at]), max(w - 2, 10))] if b['asked'] else []
        out = [f' {BOLD}{MAUVE}Go back{RESET}  {DIM}{fit(hint, max(w - 11, 1))}{RESET}']
        room = max(1, min(h // 3, 8) - len(asks))
        start = max(0, at - room + 1)
        for i in range(start, min(start + room, len(rows) + 1)):
            text, when = ('now', '') if i == len(rows) else (
                ' '.join(clean(MARK.sub('[Image]', rows[i]['text'])).split()), age(rows[i]['at']))
            text = fit(text, max(w - 10, 1))
            colour = FAINT if i == len(rows) else TEXT if rows[i]['mark'] else DIM
            out.append(f' {USER_BG + BLUE + "❯" if i == at else " "} {colour}{text}'
                       f'{" " * max(0, w - 9 - width(text))}{FAINT}{when:>5} {RESET}')
        return out + asks

    # doing it

    def as_it_is(self, tid):
        now = Thread(tid)
        now.apply(self.client.projection(tid))
        return now

    def still(self, tid, last):
        """On the worker, right before T3 is asked: it says yes and fails later"""
        now = self.as_it_is(tid)
        why = busy(now) or NEWS * (newest(now) != last)
        if why:
            raise No(why)

    def insist(self, kind, still_so=None, **fields):
        """The same command, till T3 has answered it. `still_so` is asked before each new try:
        True when T3 has it after all, No when it is not to be done any more"""
        cid, end = new_id('cc-t3-ui:'), time.monotonic() + PATIENCE
        while True:
            try:
                self.client.command(kind, cid, **fields)
                return cid
            except (Uncertain, Unsent):
                if time.monotonic() > end:
                    raise
                time.sleep(.3)
                with contextlib.suppress(Uncertain, Unsent):
                    if still_so and still_so(cid):
                        return cid

    def rolled(self, tid, cid, gone):
        end, now = time.monotonic() + PATIENCE, None
        while time.monotonic() < end:
            began = time.monotonic()
            with contextlib.suppress(Uncertain, Unsent):
                now = self.as_it_is(tid)
                failed = now.thread.get('rollbackFailure') or {}
                if failed.get('requestId') == cid:
                    raise No(clean(failed.get('message') or 'T3 does not say why'))
                if all(r['status'] == 'rolled_back' for r in now.runs.values() if r['id'] in gone):
                    return
            time.sleep(max(.05, time.monotonic() - began))
        raise No('T3 has not said yet. Look what is left before you send')

    def go_before(self, row):
        t = self.thread
        tid, last, mark = t.id, newest(t), row['mark']
        gone = {r['id'] for r in t.runs.values() if r['ordinal'] >= row['run']['ordinal']}
        text = self.with_images(row['text'])
        later = [x for i in self.lost_with(row) if i['type'] == 'user_message' and
                 not from_agent(i) and i.get('creationSource') != 'provider' and
                 i.get('messageId') != row['id'] for x in typed_of(i.get('text')) if x.strip()]
        # On disk before T3 lets go of them: up brings them back, whatever ends this window.
        # All of them: only the next one he clears cuts the list again
        mine = [[self.given_count(), x] for x in (*row['ran'], text, *later)]
        self.cleared = [*self.cleared, *mine]
        self.save()
        self.close_back()
        self.going, self.going_in, guard = 'Going back…', tid, self.guard(True)

        def as_read(x):
            # Meanwhile an image may have turned out to be gone, and its mark is words again
            return meant(self.images_folder(), x)

        def still_so(cid):
            now = self.as_it_is(tid)
            if now.thread.get('rollbackRequestId') == cid:
                return True
            self.still(tid, last)

        def run():
            guard()
            for image in MARK.findall(text):
                if image in self.image_reads:
                    self.image_reads[image].wait(5)
            self.still(tid, last)
            self.rolled(tid, self.insist(
                'checkpoint.rollback', still_so, threadId=tid, scopeId=mark['scopeId'],
                checkpointId=mark['id'], restoreFiles=False), gone)

        def done(result):
            self.going = ''
            if self.thread is not t:
                if isinstance(result, Exception):
                    self.say(f'Did not go back in the other thread: {self.named(result)}', 20)
                return
            if isinstance(result, Exception):
                if isinstance(result, (No, t3_safety.Refused)) and \
                        not any(r['status'] == 'rolled_back' for r in t.runs.values()
                                if r['id'] in gone):
                    kept = list(self.cleared)
                    for n, x in mine:
                        if [n, as_read(x)] in kept:
                            kept.remove([n, as_read(x)])
                    self.cleared = kept
                self.say(f'Did not go back: {self.named(result)}', 20)
                return
            for r in gone & t.runs.keys():  # its events may come after this
                t.runs[r] = dict(t.runs[r], status='rolled_back')
            t.timeline = None
            count = self.given_count()
            self.cleared = [[min(n, count), x] for n, x in self.cleared]
            self.follow, self.unseen = True, 0
            if self.editor.text:  # typed meanwhile, and told that enter sends it
                self.say('Back to before that message · files are as they were · '
                         'up has what went', 15)
                return
            self.recalled_now(as_read(text), len(mine) - len(row['ran']) + len(self.ran))
            self.brought = time.monotonic() + SURE
            self.say('Back to before that message · files are as they were')
        self.do(run, done)

    def recalled_now(self, text, last):
        """As up brings in one of the last so many: esc and down give back what was in the box"""
        if self.from_history():
            self.go_back()
        elif self.recall is not None:
            self.lay_by()
        self.before, self.recall = self.editor.text, max(len(self.earlier()) - last, 0)
        self.recalled = text
        self.editor.set(text)

    def fork(self, row=None):
        """A new thread that knows the talk up to before this message, or all of it"""
        why = self.not_now()
        if why:
            self.say(why)
            return
        if row and not row['last']:
            self.say('Nothing was said before the first one: /new starts afresh' if row['first']
                     else 'T3 no longer has what was said before that one')
            return
        t, fid = self.thread, new_id()
        kept, short = [r for r in t.ordered() if r['status'] not in NO_TURN and
                       (not row or r['ordinal'] <= row['last']['ordinal'])], 0
        # From a turn that was stopped or failed T3 makes no real fork: a new session, with the
        # talk pasted in as text and all of it paid for again
        while kept and kept[-1]['status'] != 'completed':
            kept.pop()
            short += 1
        if short and not kept:
            self.say('No turn has finished yet that a fork could start from')
            return
        tid, last, name = t.id, newest(t), clean(t.thread.get('title') or 'fork')
        text = self.with_images(row['text']) if row else ''
        point = {'type': 'run', 'runId': kept[-1]['id']} if kept else {'type': 'latest_stable'}
        if t.thread.get('forkedFrom'):
            name = re.sub(r' \d+$', '', name)
        if self.rewind:
            self.close_back()
        self.going, self.going_in, guard = 'Forking…', tid, self.guard(True)

        def run():
            guard()
            self.still(tid, last)
            with naming():
                title = self.free_name(name)
                self.insist('thread.fork', sourceThreadId=tid, targetThreadId=fid, title=title,
                            sourcePoint=point, createdBy='user', creationSource='web')
            if text:
                drafts = self.kept(fid)
                drafts.save({'draft': text, 'at': len(text)})
                drafts.close()
            return title

        def done(result):
            self.going = ''
            if isinstance(result, Exception):
                self.say(f'Not forked: {self.named(result)}', 20)
                return
            words = f'@{fold(result)} is the fork · it works in the same folder' + (
                f" · without the last {f'{short} turns' if short > 1 else 'turn'}, not finished"
                if short else '')
            # open() refuses with some of these, and the others are open under his fingers
            if self.thread is t and not (self.picker or self.panel or self.recipient or
                                         self.posting or self.starting or self.taking):
                # What he has typed since goes with him
                typed = self.editor.text
                self.editor.set('')
                self.open(fid)
                if self.thread.id == fid:
                    self.thread.thread = {'title': result}
                    self.editor.insert('\n\n' * bool(typed and text) + typed)
                    self.brought = time.monotonic() + SURE if text else 0
            self.say(words, 15)
        self.do(run, done)
