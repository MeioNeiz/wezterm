"""A terminal UI for T3 Code threads, with T3 as the only writer. See docs/notes/t3-ui.md"""
import argparse
import fcntl
import hashlib
import itertools
import json
import os
import queue
import re
import select
import signal
import sys
import termios
import threading
import time
import traceback
import tty
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import t3_client  # noqa: E402
import t3_safety  # noqa: E402
from t3_bang import Bang  # noqa: E402
from t3_before import Before  # noqa: E402
from t3_client import (Client, GONE_IN, T3Error, Uncertain, Unsent, VERIFIED, new_id,  # noqa: E402
                       wait_until)
import t3_link  # noqa: E402
from t3_link import Pane  # noqa: E402
from t3_images import MARK, Images, spelled  # noqa: E402
from t3_input import Editor, Keys, drawn, flat  # noqa: E402
from t3_accounts import (  # noqa: E402
    Accounts, colour as identity_colour, named_colour, pins)
from t3_setup import ACCESS, COMMANDS, SURE, Setup, effort, is_command  # noqa: E402
from t3_dial import Dial  # noqa: E402
from t3_far import Far  # noqa: E402
from t3_find import NO_ANSWER, Find  # noqa: E402
from t3_left import Inherits  # noqa: E402
from t3_lists import Lists  # noqa: E402
from t3_outside import CAPTURE, ENTER, LEAVE, RELEASE, Outside  # noqa: E402
from t3_rewind import Rewind  # noqa: E402
from t3_paste import follow, shortened  # noqa: E402
from t3_read import REFUSALS, UNREAD, Reading, letters, row_after  # noqa: E402
from t3_seek import Seek  # noqa: E402
from t3_select import Select, linking  # noqa: E402
from t3_subagents import Subagents  # noqa: E402
from t3_suggest import Suggest  # noqa: E402
from t3_update import BEFORE, HELD, SAID, Update, check  # noqa: E402
from t3_usage import Usage  # noqa: E402
from t3_vim import editor  # noqa: E402
from t3_view import (  # noqa: E402
    ANSI, BLUE, BOLD, DIM, DONE, FAINT, GREEN, JOIN, SKIP, MAUVE, PEACH, RED, RESET, RULE,
    Shell, TEAL, TEXT, Thread, USER_BG, YELLOW, age, aside, clean, clip, cut, draw, epoch, fit, flow,
    fold, from_agent, heard_lines, is_subagent, message_out, notice, opening, result_tells,
    shell_state, spell, tabs, timed, trim, user_block, when, width, wrap)

SPIN = '◐◓◑◒'
STATES = {'working': (YELLOW, 'working'), 'asking': (PEACH, 'asking'), 'errored': (RED, 'errored'),
          'parked': (MAUVE, 'parked'), 'idle': (GREEN, 'idle')}
APPROVALS = [('accept', 'Allow once'), ('acceptForSession', 'Allow for this session'),
             ('decline', 'Decline')]
APPROVAL_KINDS = ('command', 'file-read', 'file-change', 'permission', 'mcp-elicitation')
APPROVAL_NAMES = {'command': 'Command', 'file-read': 'Read a file', 'file-change': 'Change a file'}
TOLD = 'and say what to do differently'
QUIET = 0.7  # seconds without a key, and with a question in sight, before it gets the keyboard
HELP = '''**Sending**
- enter: send. A running turn reads it at its next step, and Claude moves a command it is
  waiting on to the background. It never answers a question: then it is queued, as is a
  command (/compact)
- tab, while a turn runs: queue it, as the next turn
- ctrl-enter or ctrl-x ctrl-s: send now, with all that is queued. A tool goes on, a turn that
  only writes is cut short
- ctrl-s: put the text aside. Again: bring it back
- shift-enter, alt-enter or ctrl-j: new line
- ctrl-x ctrl-e: the text in your own editor, $VISUAL. Saved and closed, it is back in the box.
  Closed with an error, as :cq does, the box stays as it was
- ctrl-v: the image on the clipboard. An image file dropped here, or its path pasted, goes
  in as the image too. Backspace takes it out whole
- a paste of more than three lines or 800 characters is one line, here and in the talk. All of
  it is sent. The same paste again or a click opens it, and ctrl-x ctrl-e shows it in full
- tab or the right arrow in an empty box: takes the grey words, the agent's guess at what you
  say next. Enter does not send them until they are taken
- up: takes back what is queued, all of it, to edit: enter sends it, tab queues it again.
  With nothing queued, earlier messages and cleared text. Down brings the draft back.
  In the box of a new thread: what was sent from that folder before
- alt-q: send a queue held by a stop
- ! first in the box: a command. Enter runs it here, in the thread's folder, also while a turn
  runs. Your next message takes it along, with the end of a long output. Esc stops it, and
  closing the window does. It has no keyboard and cd does not stay. A space before the ! makes
  it a message

**Questions and permissions**
- with nothing in the box a question takes the keyboard, a moment after the last key
- up, down, j or k move, enter or the digit chooses. Where several can be chosen they mark,
  as space does, and Submit sends. The last choice is one you type
- tab on Decline: say what to do differently, where T3 can pass it on (Claude)
- left and right, or shift-tab: the other questions of a form
- any other letter starts a message instead. With one in the box nothing is answered: send
  it, clear it, or ctrl-s to put it aside first
- tab: to the message box, and back to the question
- pgup, pgdn or the wheel: read a long one to its end. A permission can be allowed only then

**Stopping and leaving**
- esc: stop the running turn (twice while it is asking). Queued messages are held
- vim keys, from editorMode in ~/.claude/settings.json: the first esc is vim's, the next stops
- esc twice in an empty box with nothing running, or /rewind: your earlier messages. Enter
  goes back to before one, once more to be sure. Only the talk: files stay as they are, and
  nothing brings back what goes. With vim keys one more esc first, to leave insert
- tab in that list, or /branch from now: a fork, a new thread that knows the talk up to there
  and works in the same folder
- ctrl-c: clear the box (up or ctrl-y brings it back); on an empty box, twice detaches
- ctrl-d on an empty box: detach. The agent keeps running in T3 and the draft is kept

**Looking**
- wheel, pgup, pgdn, home, end: scroll. Shift-drag selects text in WezTerm
- click in the box: the cursor goes there
- drag: select and copy. Two clicks take a word, three a line. Any key ends it
- click a link: the browser opens it. A name, an id or a path: copy all of it
- click a tool's row, or any that is cut short: all of it, there. Its first line closes it
- Alt-C or /copy: freeze the screen, for WezTerm's own selecting. Esc goes live
- /new, or the first row of ctrl-p: type the first message, enter starts the thread
- /clear, /resume, /diff and /status, alone in the box, are /new, ctrl-p, ctrl-t and /id
- /model, /effort, /mode: change this one. Shift-tab: plan mode
- shift-up, shift-down: its effort, by one. Alt-p: the list of models. As well for a new one
- /rename NAME: this thread. Alone: T3 writes a name from what was said
- /id: the full thread and session IDs
- /usage: the limits of each account, and when they reset. Nothing goes to the agent
- /restart: this window on the newest version. Left alone for a while it does so by itself
- ctrl-t: review file changes. a: all turns. tab: next file. esc: back
- ctrl-o: tool output and reasoning in full
- ctrl-p: threads. Typing finds them by name, archived ones too, and by what was said in them.
  NAME@pc is one of the other machine (~/.config/wezterm/t3-far): enter opens it in a tab
- a subagent's row, or the line over the box while any work: a click opens it, as does ctrl-p,
  below its thread. It is only read, but what it asks is answered there. Esc twice stops it
  alone, and its agent goes on, but not one of Codex's own. Ctrl-g goes back
- ctrl-g: previous. ctrl-x: toggle thread list. ctrl-l: redraw
- ? in an empty box, or /help: this page
- /: commands and skills, @: files, as you type. Enter or tab takes the one marked, esc closes
- @ in an empty box: agents too, for a message to one. @@ types a literal @. ctrl-n: messages
- /find, or alt-up and then /: find text in this talk. Up is an older place, down a newer one.
  Enter ends the typing: then N and n do that, / asks anew, and esc or any other key goes back
  to the box. Of tool output, what ctrl-o has shown is found
- alt-up, alt-down: your messages, one back or on. { and } as well from there
- ctrl-r: search what was sent here
- /mail NAME TEXT: native inbox. /mail t3:ID TEXT: queue a T3 turn. NAME@mac: over there'''


# As the odd badge of statusline.sh
ODD = '\x1b[48;2;250;179;135m\x1b[38;2;30;30;46m'
NOT_ITS_OWN = ('user_message', 'notification', 'system_notice', 'checkpoint', 'handoff', 'error',
               'run_interrupt_request', 'run_interrupt_result')
WRITING = ('user_message', 'assistant_message', 'reasoning', 'plan')
STALE = 120  # seconds, of another machine's list


def tail(value):
    return clean(value)[-6:]


def cache_folder(cache=None):
    return Path(cache or os.getenv('XDG_CACHE_HOME') or Path.home()/'.cache')/'cc-t3-ui'


class Drafts:
    """One file a thread: the unsent text, and what was on its way when the UI ended.
    Locked while open, so a second window on the thread cannot overwrite it"""
    FREE = 3  # s unlocked before another window takes it: time to start this one again

    def __init__(self, base, tid, cache=None, prefix=''):
        root = cache_folder(cache)
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = root/(prefix + hashlib.sha256(f'{base}\0{tid}'.encode()).hexdigest()[:32] + '.json')
        lock = self.path.with_suffix('.lock')
        self.lock = self.held(lock) or open(lock, 'w')
        self.saved = None
        self.pending = self.writer = None
        self.condition = threading.Condition()
        self.closed = False
        self.free_since = None
        self.mine = self.locked()

    @staticmethod
    def held(path):
        """The lock this window had when it restarted itself"""
        try:
            fd = int(os.environ[HELD])
            if not os.path.samestat(os.fstat(fd), path.stat()):
                return None
        except (KeyError, ValueError, OSError):
            return None
        del os.environ[HELD]
        os.set_inheritable(fd, False)
        return os.fdopen(fd, 'w')

    def locked(self):
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def take(self):
        """Whether the window that had it has ended, and it is this one's from now on"""
        if self.mine or not self.locked():
            self.free_since = None
            return False
        now = time.monotonic()
        self.free_since = self.free_since or now
        self.mine = now - self.free_since >= self.FREE
        if not self.mine:
            fcntl.flock(self.lock, fcntl.LOCK_UN)
        return self.mine

    def load(self):
        try:
            record = json.loads(self.path.read_text()) if self.mine else {}
        except (OSError, ValueError):
            record = {}
        return record if isinstance(record, dict) else {}

    def save(self, record, background=False):
        if not self.mine:
            return
        with self.condition:
            if background:
                if not self.writer:
                    self.writer = threading.Thread(target=self.flush, daemon=True)
                    self.writer.start()
                self.pending = record
                self.condition.notify()
                return
            # A synchronous send/exit supersedes queued autosaves, but must
            # follow a rename that has already begun.
            self.pending = None
            while getattr(self, 'writing', False):
                self.condition.wait()
            self.write(record)

    def flush(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed:
                    return
                record, self.pending, self.writing = self.pending, None, True
            try:
                self.write(record)
            except OSError:
                pass  # Retry on the next tick. Synchronous saves propagate errors.
            finally:
                with self.condition:
                    self.writing = False
                    self.condition.notify()

    def write(self, record):
        if record == self.saved:
            return
        new = self.path.with_suffix(f'.{os.getpid()}')
        fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump(record, f)
        os.replace(new, self.path)
        self.saved = json.loads(json.dumps(record))

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify()
        if self.writer:
            self.writer.join()
        if not self.lock.closed:
            # Not by closing alone: a process that is being started has a copy till it runs
            fcntl.flock(self.lock, fcntl.LOCK_UN)
            self.lock.close()

    def discard(self):
        self.close()
        if self.mine:
            for path in (self.path, self.path.with_suffix('.lock')):
                path.unlink(missing_ok=True)


UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
ID = re.compile(rf'(\s*)[\'"`]?\b((?:[\w-]+:)*{UUID}(?::[\w-]+)*)[\'"`]?')


class App(Setup, Select, Seek, Lists, Find, Far, Rewind, Reading, Update, Bang, Images, Subagents,
          Usage, Suggest, Outside, Dial, Inherits, Before):
    def __init__(self, client, want=None, mail=None):
        self.client, self.want, self.mail = client, want, mail
        self.events = queue.SimpleQueue()
        self.jobs = queue.SimpleQueue()
        self.mail_jobs = queue.SimpleQueue()
        self.list_jobs = queue.SimpleQueue()
        self.mail_reasons = {}
        self.mail_hint = ''
        self.retry_target = self.retry_confirm = self.retrying = None
        self.wake_r, self.wake_w = os.pipe()
        os.set_blocking(self.wake_w, False)
        self.keys, self.shell = Keys(), Shell()
        self.accounts = getattr(client, 'accounts', None) or Accounts(client)
        self.setup()
        self.thread = self.drafts = self.pane_link = None
        self.editor = Editor()
        self.sending, self.lost = [], []
        self.on_worker = {}  # by mid, those whose answer is to come, whatever thread is open
        self.running, self.dirty = True, True
        self.link = 'connecting'
        self.notice, self.notice_until = '', 0
        self.picker = want is None
        self.filter, self.picked = Editor(), 0
        self.help = self.expanded = False
        self.identity = self.frozen = None
        self.mouse = True
        self.setup_select()
        self.setup_seek()
        self.setup_lists()
        self.setup_find()
        self.setup_far()
        self.setup_rewind()
        self.setup_usage()
        self.setup_suggest()
        self.setup_outside()
        self.setup_dial()
        self.setup_reading()
        self.setup_update()
        self.setup_images()
        self.setup_bang()
        self.stash, self.before, self.cleared, self.recalled = '', '', [], None
        self.asked, self.ask_top, self.ask_page = None, 0, 0
        self.focus = None
        self.choice_row, self.choice_y = 0, None
        self.hues, self.hue_asked = {}, None
        # Other agents' by their names, the ones to look up, and the pins they are for
        self.their_hues, self.to_ask, self.pinned = {}, [], None
        self.half = {}  # answers in words not sent yet, by (request, question)
        self.asked_in = {}  # the thread of each request that was in front
        self.answered = set()  # requests
        self.forms = {}  # how far each question form was filled in, by request
        self.leave_until = self.stop_until = 0
        self.stopping = self.stopped = self.cold = None
        self.costs = self.back = False  # what the question about `cold` says it does
        self.wake = None, 0  # the cold thread alt-q was refused for, and till when it may ask again
        self.given, self.stop_next = set(), set()  # message ids
        self.last_words = '', ''  # the agent's last message, and its start
        self.seeded = {}  # threads T3 is writing a title for: the one they have till then
        self.crossed = 0  # when ctrl-x was pressed: ctrl-s after it is send now
        self.last_key, self.asked_at, self.waved = 0, (None, 0), None  # see attend()
        self.last_press, self.repeats, self.sure_at = (None, 0), False, 0  # see sure()
        self.eager = {}  # those meant for the turn that runs: the turn asked to take each
        self.meant = {}  # by thread, those of `eager` when it was left
        self.behind = {}  # typed while it asked something: they go with the next message
        self.left = set()  # those of them T3 did not move up: they wait for the next turn
        self.early = None  # an enter given before the thread was here: its text, whether to queue it
        self.first_keys = []  # keys from before the thread was found, for its box
        self.blind = False  # the first of them are from before the window
        self.recall = self.recalled = self.taken = None
        self.taking = None  # queued messages on their way back into the box
        self.ask_again = None  # what to do once T3 is there, as its answer about them was lost
        self.untaken = []  # those of last time
        self.cache, self.bodies, self.today = {}, {}, None
        self.partial = {}
        self.review = self.review_span = None
        self.previous = None
        self.places = {}
        self.demo = False
        self.addressing = self.recipient = self.mail_result = None
        self.posting = self.polling = self.show_mail = False
        self.next_mail, self.mail_offset = 0, 0
        self.history, self.inbox = [], []
        self.remember = self.machine = None
        self.fresh = False  # opened for a new thread, so not on the last one
        self.inset = 0
        self.sidebar, self.backdrop = False, []
        self.cache_root, self.loading = None, []
        self.follow, self.top = True, (0, 0)
        self.widths, self.kept_place = {}, None  # by thread: the width its `top` is for
        # The first row drawn when less than a window is left below `top`, and whether it was
        # scrolling that came there
        self.page_top, self.scrolled = None, False
        self.screen, self.size = [], (0, 0)
        self.cursor = None
        self.unseen = 0
        client.on_event = lambda name, value: self.post(('t3', name, value))

    # between threads

    def post(self, event):
        self.events.put(event)
        try:
            os.write(self.wake_w, b'.')
        except OSError:
            pass

    def work(self, jobs):
        while True:
            job = jobs.get()
            if job is None:
                return
            run, done = job
            try:
                result = run()
            except Exception as error:  # the UI shows it; a dead worker would say nothing
                result = error
            self.post(('done', done, result))

    def do(self, run, done=lambda result: None):
        self.jobs.put((run, done))

    def apart(self, run, done=lambda _: None):
        """A job no other has to wait for"""
        jobs = queue.SimpleQueue()
        for job in ((run, done), None):
            jobs.put(job)
        threading.Thread(target=self.work, args=(jobs,), daemon=True).start()

    def mail_do(self, run, done=lambda result: None):
        self.mail_jobs.put((run, done))

    def list_do(self, run, done=lambda result: None):
        self.list_jobs.put((run, done))

    def named(self, text):
        """T3's words for a person: a thread by its name, its other ids left out"""
        def name(m):
            row = self.shell.threads.get(m[2])
            if not row and self.thread and self.thread.id == m[2]:
                row = self.thread.thread
            title = ' '.join(clean((row or {}).get('title')).split())
            return f'{m[1]}“{title}”' if title else ''
        return ID.sub(name, str(text)).replace(' ()', '')

    def say(self, text, seconds=8):
        text = self.named(text)
        self.notice, self.notice_until = text, time.time() + seconds
        self.dirty = True

    # which thread

    def open(self, tid):
        if self.thread and self.thread.id == tid:
            self.picker = False
            return
        if self.starting:
            self.say('A new thread is still starting' if self.starting['state'] == 'starting'
                     else 'Esc first, to leave the thread that did not start')
            return
        if self.posting or self.recipient:
            self.say('Finish your message or use esc first')
            return
        if self.taking and not self.ask_again:
            self.say('Still taking back what was queued', 3)
            return
        if self.thread:
            self.places[self.thread.id] = (self.top, self.follow, self.unseen)
            # Ctrl-g from a subagent is back to its parent, and from there where it went before
            if self.shell.top(self.thread.id) != self.shell.top(tid):
                self.previous = self.thread.id
        self.mail_result, self.history, self.next_mail = None, [], 0
        self.loading = self.screen[1:-4] if self.thread and not self.inset else []
        self.leave()
        self.put_up(Thread(tid), self.kept(tid))
        self.client.subscribe(self.stream(self.thread), 'orchestration.subscribeThread',
                              {'threadId': tid})
        self.listen()

    def cache_folder(self):
        return cache_folder(self.cache_root)

    def kept(self, tid, prefix=''):
        return Drafts(self.client.base, tid, self.cache_root, prefix)

    def put_up(self, thread, drafts, kept=None):
        self.thread, self.drafts, tid = thread, drafts, thread.id
        self.partial, self.bodies = {}, {}
        self.notice = ''
        self.expanded, self.turned = False, set()
        self.panel = self.moving = self.changing = self.warned = None
        self.given, self.stop_next, self.left = set(), set(), set()
        # Those it was left with go on ahead of new ones
        self.eager, self.behind = dict.fromkeys(self.meant.pop(tid, ())), {}
        self.early = self.guess = None
        self.search = self.shut = self.seek = None
        kept = self.read_since(drafts.load() if kept is None else kept)
        follow(self.cache_folder()/'pastes')
        self.editor = editor(kept.get('draft', ''), kept.get('at'))
        self.recipient = self.kept_recipient(kept)
        # Whether these arrived is only known once the history is here
        self.lost, self.sending, self.taking, self.ask_again = [], [], None, None
        for m in kept.get('sending') or []:
            still = self.on_worker.get(m['mid'])
            if still:
                still['text'] = m['text']
                self.given.add(m['mid'])
                if still.get('now'):
                    self.eager.setdefault(m['mid'])
            (self.sending if still else self.lost).append(still or m)
        self.untaken = kept.get('taking') or []
        self.open_ran(tid, kept)
        self.half_answers = kept.get('answers') or []
        self.fill_in(self.half_answers)
        self.cache, self.focus, self.recall, self.stopping, self.cold = {}, None, None, None, None
        self.stopped = None
        self.recalled, self.taken, self.before = None, None, ''
        self.stash = kept.get('stash') if isinstance(kept.get('stash'), str) else ''
        self.cleared = [list(c) for c in kept.get('cleared') or []]
        self.asked, self.ask_top, self.ask_page = None, 0, 0
        self.top, self.follow, self.unseen = self.places.get(tid, ((0, 0), True, 0))
        self.page_top, self.scrolled = None, False
        self.picker = False
        if not self.drafts.mine:
            self.say('open in another window too: this one keeps no draft until that one closes')

    def kept_recipient(self, kept):
        r = kept.get('recipient')
        valid = (isinstance(r, dict) and r.get('on') in ('pane', 't3')
                 and all(isinstance(r.get(k), str) and r[k]
                         for k in ('name', 'target', 'mid'))
                 and re.fullmatch(r'[0-9a-f-]{36}', r['mid'])
                 and all(isinstance(r.get(k), (str, type(None)))
                         for k in ('host', 'kind', 'sent', 'first')))
        if r is not None and not valid:
            self.say('Invalid saved recipient. Choose the recipient again before sending.')
        return dict(r, host=r.get('host')) if valid else None

    def take_drafts(self):
        """The other window on this thread has ended, or its connection has: what it left goes
        with what was typed here, and nothing of either is lost"""
        if not self.thread or not self.thread.loaded or self.posting or self.starting or \
                self.drafts.mine:
            return
        # Never from under his fingers: an enter was meant for what was there before
        if time.monotonic() - self.last_key < QUIET or not self.drafts.take():
            return
        kept = self.read_since(self.drafts.load())
        text, stash = kept.get('draft') or '', kept.get('stash') or ''
        used = self.editor.text or self.before or self.recipient or self.from_history()
        self.cleared = [*(list(c) for c in kept.get('cleared') or []), *self.cleared][-20:]
        if self.stash:
            self.clear(stash)
        else:
            self.stash = stash
        if used:
            self.clear(text)
        else:
            self.editor = editor(text, kept.get('at'))
            self.recipient = self.kept_recipient(kept)
        self.take_answers(kept.get('answers') or [])
        self.lost += kept.get('sending') or []
        self.untaken += kept.get('taking') or []
        self.ran = self.ran_joined(self.ran_kept(kept), self.ran)
        self.save()
        if self.lost or self.untaken:
            # Only a new snapshot tells settle() whether they arrived
            self.client.subscribe(self.stream(self.thread), 'orchestration.subscribeThread',
                                  {'threadId': self.thread.id})
        self.dirty = True
        self.say('the other window has closed: ' + (
            'this one keeps its draft now' if not text.strip() else
            'up brings back its unsent text' if used else 'its unsent text is in the box'))

    def take_answers(self, saved):
        """A question opens in every window by itself, so a form here may well be untouched"""
        forms, half, self.forms, self.half = self.forms, self.half, {}, {}
        self.fill_in(saved)
        theirs, words = self.forms, self.half
        self.forms, self.half = {**theirs, **forms}, {**words, **half}
        for rid in forms.keys() & theirs.keys():
            f, old = forms[rid], theirs[rid]
            typed = [k for k, text in half.items() if k[0] == rid and text.strip()]
            if not (typed or f['answers'] or f['marked'] or f['sent'] or
                    any(marked for _, marked in f['places'].values())):
                self.forms[rid] = old
                self.half.update({k: text for k, text in words.items() if k[0] == rid})
                if self.focus is f:
                    self.enter_focus()
                continue
            f['answers'] = {**old['answers'], **f['answers']}
            f['places'] = {**old['places'], **f['places']}
            for k in typed:
                if words.get(k, half[k]) != half[k]:
                    self.clear(words[k])

    @staticmethod
    def stream(thread):
        """Named by thread: events of the last one may still be queued after a switch"""
        return 'thread ' + thread.id

    def leave(self):
        if self.thread:
            self.mind_dial(True)
            self.closed_words(True)
            self.save()
            self.leave_ran()
            waits = self.thread.loaded and self.reads_now() and set(self.eager) & (
                self.coming() | {q.get('userMessageId') for q in self.thread.queued()})
            tid, mids, end = self.thread.id, list(self.eager), time.monotonic() + 10
            self.client.unsubscribe(self.stream(self.thread))
            self.client.unsubscribe(self.guesses(self.thread))
            self.drafts.close()
            self.sending = []
            self.thread = None
            if waits:
                self.meant[tid] = mids
                away = lambda: time.monotonic() < end and getattr(self.thread, 'id', '') != tid
                # Once T3 has them all, and without the next thread's messages waiting for it
                self.do(lambda: self.apart(lambda: self.see_off(tid, mids, away)), lambda _: None)

    def finish(self):
        """Closing: T3 gets what was sent just now, if it answers soon"""
        if self.thread:
            self.mind_dial(True)
            given, tid, mids = threading.Event(), self.thread.id, list(self.eager)
            end = time.monotonic() + 1
            if mids and self.reads_now():
                self.do(lambda: self.see_off(tid, mids, lambda: time.monotonic() < end))
            self.do(given.set)
            given.wait(1)

    def see_off(self, tid, mids, going):
        """hurry() for a thread no longer on the screen, so T3 is asked how it stands. What is
        left at the end, or once the turn asks something, T3 keeps in its queue, in order"""
        asked = None
        while going():
            began, now = time.monotonic(), Thread(tid)
            try:
                now.apply(self.client.projection(tid))
                run, rows = now.active(), self.for_now(now, mids)
                if not rows or now.pending() or now.compacting() or now.left_over():
                    return
                if run and asked != (run['id'], rows[0]['id']):
                    asked = run['id'], rows[0]['id']
                    self.move_up(tid, rows[0], run)
            except T3Error as error:
                if not str(error).endswith(GONE_IN):
                    return
            time.sleep(max(.03, time.monotonic() - began))

    def save(self, background=False):
        if self.thread and not self.posting:
            record = self.record()
            if self.starting:
                record['launch'] = self.starting['launch']
            self.drafts.save(record, background=background)

    def record(self):
        pending = [{k: m[k] for k in ('cid', 'mid', 'text')} for m in self.sending]
        text, at, cleared = self.editor.text, self.editor.place, self.cleared
        if self.from_history():
            text, at = self.before, len(self.before)
        elif self.before.strip():
            cleared = [*cleared, [len(self.sent()), self.before]]
        if self.half_edited() and not self.panel:
            cleared = [*cleared, [self.given_count(), self.half_edited()]]
        return dict(recipient=self.recipient, draft=text, at=at, sending=self.lost + pending,
                    stash=self.stash, cleared=cleared, answers=self.unanswered(),
                    taking=self.untaken + (self.taking or []), ran=self.ran_record())

    def unanswered(self):
        """What is filled in so far of the questions still open here, as JSON has it"""
        if not self.thread.loaded:
            return self.half_answers  # what is still open is not known yet
        out = []
        for request, _ in self.thread.pending() if self.forms else []:
            rid = request['id']
            f = self.forms.get(rid)
            if f:
                places = {**f['places'], f['index']: (f['at'], f['marked'])}
                out.append({'id': rid, 'index': f['index'], 'answers': dict(f['answers']),
                            'places': [[i, at, sorted(marked)]
                                       for i, (at, marked) in sorted(places.items())],
                            'half': [[i, text] for (r, i), text in sorted(self.half.items())
                                     if r == rid]})
        return out

    def closed_words(self, leaving=False):
        """What was typed for a question that is closed, and was not its answer: up has it.
        leaving: that of one still in front too, and what record() has no place for"""
        t, found = self.thread, []
        if not t.loaded or not self.half:
            return
        still = {r['id'] for r, _ in t.pending()}
        for rid, index in list(self.half):
            if self.asked_in.get(rid) != t.id or rid not in self.answered and (
                    rid in still and not (leaving and rid not in self.forms) or
                    not leaving and self.focus and self.focus['id'] == rid):
                continue
            text = self.half.pop((rid, index))
            if rid not in self.answered and text.strip():
                found.append(text)
        for text in found:
            self.clear(text)
        if found and not leaving:
            self.say('That question is closed · up brings back what you typed for it')

    def fill_in(self, saved):
        for s in saved:
            try:
                self.asked_in[s['id']] = self.thread.id
                places = {i: (at, set(marked)) for i, at, marked in s['places']}
                at, marked = places[s['index']]
                self.forms[s['id']] = {'id': s['id'], 'index': s['index'], 'at': at,
                                       'marked': marked, 'answers': dict(s['answers']),
                                       'places': places, 'sent': False}
                self.half.update({(s['id'], i): text for i, text in s['half']})
            except (KeyError, TypeError, ValueError):
                pass

    def unfinished(self):
        """A thread asked for and never seen to start. The same id again: T3 makes only one"""
        for path in self.remember.parent.glob('new-*.json'):
            try:
                kept = json.loads(path.read_text())
                launch = kept['launch']
                if launch['base'] != self.client.base:
                    continue
                drafts = self.kept('new:' + launch['cid'], 'new-')
            except (OSError, ValueError, KeyError, TypeError):
                continue
            mine = drafts.mine
            drafts.close()
            if mine:
                return launch, kept

    def settle(self):
        """After a snapshot: what was on its way last time either arrived or is a draft"""
        for m in self.lost:
            if not self.thread.has_message(m['mid']):
                self.put_back(m['text'])
                self.ran_back(m['mid'])
                self.say('a message from last time was never accepted: it is in the box')
        steered, runs = self.steered(), self.thread.runs
        back = [q['text'] for q in self.untaken if q['mid'] not in steered and
                (runs.get(q['run']) or {}).get('status', 'cancelled') == 'cancelled']
        if back:
            self.to_box(back)
            self.say('what was taken out of the queue last time is in the box')
        self.lost, self.untaken = [], []

    def put_back(self, text):
        if self.from_history():
            self.go_back()
        if self.editor.text.strip():
            self.editor.set(text + '\n\n' + self.editor.text)
        else:
            self.editor.set(text)

    # T3

    def on_t3(self, name, value):
        if name == 'link':
            was, self.link = self.link, value
            if value is True and was not in (True, 'connecting'):
                self.say('reconnected', 3)
            if value is True:
                for m in self.sending:
                    if m['state'] == 'unconfirmed':
                        self.dispatch(m)
                if self.ask_again:
                    self.ask_again()
                if self.starting and self.starting['state'] == 'unsure':
                    self.launch()
        elif name == 'shell':
            first = not self.shell.loaded
            self.shell.apply(value)
            if self.seeded:
                self.named_by_t3()
            if first and self.shell.loaded:
                self.picked = self.first_pick()
                self.do(self.know_accounts, lambda _: None)
            back = first and self.shell.loaded and self.remember and not self.want and \
                not self.fresh
            left = back and self.unfinished()
            if left:
                self.begin(*left)
            elif back:
                try:
                    saved = self.remember.read_text()
                    if saved in self.shell.threads:
                        self.want = saved
                except (OSError, UnicodeError):
                    pass
            if first and self.shell.loaded and self.want:
                try:
                    self.open(self.shell.find(self.want)['id'])
                except ValueError as error:
                    self.picker, self.missed = True, self.want
                    self.say(str(error), 30)
                self.want = None
            early, self.first_keys = self.first_keys, []
            if self.blind:
                # The enter behind words typed blind may be here only now. They may have been for
                # something else, a password too, so he sees them before one of his sends them
                early = [('key', 'c-j') if k == 'key' and v.endswith('enter') else (k, v)
                         for k, v in early if (k, v) != ('key', 'tab')]
                self.blind, self.brought = False, time.monotonic() + SURE
                if self.thread and self.editor.text.strip():
                    self.editor.to_end()  # nor did he see the draft that was left here
                    self.editor.insert('\n')
            for kind, value in early:
                if self.thread:
                    self.key(kind, value)
                elif self.picker and kind in ('text', 'paste'):
                    self.key(kind, value)
                else:
                    break  # in the list an enter would open any of them
        elif self.thread and name == self.stream(self.thread):
            t, before = self.thread, len(self.thread.turnItems)
            t.apply(value)
            if value.get('kind') == 'snapshot':
                self.loading = []
                self.settle()
                early, self.early = self.early, None
                if early:
                    self.notice = ''
                    # Only now is it known to be a subagent, if T3 does not list it
                    if self.editor.text == early[0] and not self.only_reads():
                        self.put_in(*early)
                if self.remember and self.remember.parent.is_dir() and not self.subagent():
                    try:
                        tmp = self.remember.with_suffix(f'.{os.getpid()}.tmp')
                        tmp.write_text(t.id)
                        os.replace(tmp, self.remember)
                    except OSError:
                        self.say('Could not remember the last thread')
                self.inspect()
            elif not self.follow:
                self.unseen += max(len(t.turnItems) - before, 0)
            if self.focus and not self.focus.get('gone') and \
                    not any(r['id'] == self.focus['id'] for r, _ in t.pending()):
                # Something was typed: focus_key puts it in the box with the next key
                kept = self.half.get((self.focus['id'], self.focus['index']))
                if self.focus['sent'] or not kept:
                    self.focus = None
                else:
                    self.focus['gone'] = True
                self.say('that question is closed')
            self.closed_words()
            self.ran_with()
            if self.stopping and self.stopping not in [r['id'] for r in t.runs.values()
                                                       if r['status'] not in ('completed', 'failed',
                                                                              'interrupted',
                                                                              'cancelled')]:
                self.stopped, self.stopping = self.stopping, None
            if self.stopped:
                self.after_stop(t.runs.get(self.stopped) or {})
            if self.stop_next:
                self.stop_what_starts()
            if self.eager:
                self.hurry()
        elif self.thread and name == self.guesses(self.thread):
            self.guess = value
        self.dirty = True

    def guard(self, allow_cold=False):
        """Bound now, run by the worker"""
        return t3_safety.guard(self.thread, allow_cold)

    def inspect(self):
        def done(result):
            # Check cold status again on submit. A snapshot can arrive after a send.
            if isinstance(result, t3_safety.Refused) and result.kind != 'cold':
                self.say(str(result), 30)
        self.do(self.guard(), done)

    def submit(self, later=False):
        text, t = self.editor.text, self.thread
        if not t or not text.strip() and not self.starting:
            return
        if MARK.search(text) and (self.recipient or text.startswith('/mail ')):
            self.say('A message to an agent cannot have an image: delete it to send')
            return
        if self.recipient:
            self.mail_send(text, self.recipient)
            return
        if self.in_shell():
            self.run_typed()
            return
        if text.strip() in ('/help', '/id', '/copy', '/quit', '/exit', '/detach', '/restart',
                            '/rewind', '/branch', '/usage') or \
                text.startswith('/mail ') and not self.subagent():
            self.slash(text.strip())
            return
        if re.fullmatch(r'/find( [^\n]*)?', text.strip()):  # with more lines it is a message
            self.seek_command(text)
            return
        if self.by_their_name(text.strip()):
            return
        if re.fullmatch(rf"/({'|'.join(COMMANDS)})( [^\n]*)?", text.strip()) or \
                re.fullmatch(r'/new\s.*', text.strip(), re.DOTALL):
            if self.slash_setup(text.strip()):
                self.editor.set('')
            return
        if self.starting:
            self.first(text)
            return
        if not self.only_reads():
            self.put_in(text, later)

    def put_in(self, text, later=False):
        t = self.thread
        if self.going and self.going_in == t.id:
            self.say(self.going + ' then enter sends this')
            return
        if t.ended:
            self.say(t.ended)
            return
        if not t.loaded:
            self.early = text, later
            self.say('still loading, then this is sent · esc keeps it here', 30)
            return
        if self.cold == text and not self.sure():
            return
        held = any(q.get('queueHeld') for q in t.queued())
        # Meant for the turn that runs or comes next, though it may not be given to it yet
        now = not later and not is_command(text) and \
            bool(t.active() or self.coming() or t.queued())
        if held:
            self.eager.update((mid, None) for mid in self.for_this_turn())
        message = {'cid': new_id('cc-t3-ui:'), 'mid': new_id(), 'text': text,
                   'mode': {'type': 'queue_after_active'}, 'held': held,
                   'now': now and not t.pending(),
                   'state': 'sending', 'back': self.cold == text and self.back,
                   'cold': self.cold == text and self.costs or
                   bool(self.warned) and self.warned == (t.id, t.next_session()[0])}
        if message['now']:
            self.eager.update(self.behind)
            self.behind = {}
        elif now:
            # Not moved up by itself once answered: it might answer the next question
            self.behind[message['mid']] = None
        message['ahead'] = self.takes_along(text, message['mid'])
        self.lay_by()
        self.cold = self.taken = self.warned = None
        self.editor.set('')
        self.sending.append(message)
        self.save()
        self.follow, self.unseen = True, 0
        self.dispatch(message)

    def reads_now(self):
        """Whether the turn that runs, or is about to, may be given a message. One that asks
        would take it for the answer, one that is stopped would lose it"""
        t, run = self.thread, self.thread.active()
        if t.pending() or self.stopping or self.stop_next & self.coming() or t.left_over():
            return False
        if not run:
            return bool(self.coming()) or any(not q.get('queueHeld') for q in t.queued())
        return not t.compacting()

    def hurry(self):
        """T3 queues what comes while a turn is still starting. Asked to, it hands it over
        as soon as it can, unless that turn ends first: then the next one is asked. The next
        message only once this one has left the queue: T3 says yes before it hands it over,
        and one asked for in between would pass it"""
        run, rows = self.thread.active(), self.for_now()
        if not run or not rows or not self.reads_now():
            return
        tid, mid, eager = self.thread.id, rows[0]['userMessageId'], self.eager
        if eager[mid] == run['id']:
            return
        eager[mid] = run['id']

        def done(result):
            self.left.discard(mid)
            if isinstance(result, T3Error) and not str(result).endswith(GONE_IN):
                self.left.add(mid)
            if isinstance(result, (Uncertain, Unsent)) and eager.get(mid) == run['id']:
                eager[mid] = None  # asked again with the next change in the thread
        self.do(lambda: self.move_up(tid, rows[0], run), done)

    def for_now(self, thread=None, mids=None):
        """As typed: T3 puts one that came too late for its turn at the end of the queue"""
        rows = {q.get('userMessageId'): q for q in (thread or self.thread).queued()
                if not q.get('queueHeld')}
        return [rows[mid] for mid in (self.eager if mids is None else mids) if mid in rows]

    def for_this_turn(self):
        """Those of the user in the queue that a turn can read as it runs"""
        return [run['userMessageId'] for run, m in self.queued_by_me()
                if m and not is_command(m.get('text') or '')]

    def release(self, tid):
        """The held ones go first. T3 lets them go for a new message too, but starts that one
        ahead of them"""
        try:
            self.client.command('queue.resume', threadId=tid)
        except T3Error as error:
            if isinstance(error, (Uncertain, Unsent)):
                raise

    def sure(self):
        """Whether a key pressed again was meant, not the first one held down"""
        if self.repeats:
            # On a busy PC the next repeat may be late
            self.sure_at = max(self.sure_at, time.monotonic() + SURE)
        return not self.repeats and time.monotonic() > self.sure_at

    def send_held(self):
        tid, (asked, until) = self.thread.id, self.wake
        again = asked == tid and time.time() < until
        if again and not self.sure():
            return
        guard, self.wake = self.guard(again), (None, 0)
        self.eager.update((mid, None) for mid in self.for_this_turn())

        def run():
            guard()
            self.client.command('queue.resume', threadId=tid)

        def done(result):
            if isinstance(result, t3_safety.Refused) and result.kind == 'cold':
                self.wake, self.sure_at = (tid, time.time() + 8), time.monotonic() + SURE
                self.say('alt-q again to send · Reloading this chat uses extra quota')
            elif isinstance(result, Exception):
                self.say(f'not resumed: {result}')
        self.do(run, done)

    def move_up(self, tid, row, run):
        self.client.command('queued-message.promote-to-steer', threadId=tid,
                            queuedRunId=row['id'], targetRunId=run['id'])

    def ahead(self, mid):
        """Whether one sent before it for the same turn may still be in T3's queue"""
        queued = {q.get('userMessageId') for q in self.thread.queued()} | self.coming()
        return any(m in queued for m in itertools.takewhile(lambda m: m != mid, self.eager))

    def dispatch(self, message):
        self.mind_dial(True)
        message['state'] = 'sending'
        self.on_worker[message['mid']] = message
        self.given.add(message['mid'])
        # T3 then decides, as the turn may have ended: steer, queue or start. Never past one
        # that waits in its queue: this one then waits there too, for hurry()
        now = message.get('now')
        intent = {'deliveryIntent': 'auto'} if now and self.reads_now() and \
            not self.ahead(message['mid']) else {}
        if now:
            self.eager.setdefault(message['mid'])
            self.eager.update((mid, None) for mid in self.left if mid in self.eager)
        t = self.thread
        if not t.runs and not t.messages and \
                re.fullmatch(r'New thread \d\d:\d\d( \d+)?', t.thread.get('title') or ''):
            message.setdefault('seed', t.thread['title'])
        if message.get('seed'):
            # T3 writes the title from the message, and keeps this one when it cannot
            intent['titleSeed'] = self.seeded[t.id] = message['seed']
        tid, guard = self.thread.id, self.guard(message['cold'])
        given = message['text']  # an image that fails is taken out of the message's own
        archived, title = self.archived(), clean(self.thread.thread.get('title'))
        sid = self.thread.sid()

        def run():
            text = self.once_read(given)
            # A repeat of a command T3 may already have is not a new message to refuse
            if not message.get('tried'):
                if archived and not message.get('back'):
                    message['clash'] = self.name_taken(title, tid, sid)
                guard()
                if archived and not message.get('back'):
                    raise t3_safety.Refused('archived', 'archived')
            if 'attachments' not in message:
                message['attachments'] = self.hand_over(tid, message['mid'], text)
            if archived:
                self.unarchive(tid, message)
            if message.get('held'):
                self.release(tid)
                message['held'] = False
            message.setdefault('tried', True)
            return t3_client.message(self.client, tid, message['mid'],
                                     message.get('ahead', '') + spelled(text),
                                     message['cid'], message['mode'], by='user',
                                     attachments=message['attachments'], **intent)

        def done(result):
            self.on_worker.pop(message['mid'], None)
            if message not in self.sending:
                return
            if isinstance(result, Uncertain):
                message['state'] = 'unconfirmed'
                if self.client.link_up.is_set():
                    self.dispatch(message)
                return
            if isinstance(result, Unsent) and message.get('tried') == 'unsure':
                message['state'] = 'unconfirmed'
                return
            self.sending.remove(message)
            if isinstance(result, Exception):
                self.given.discard(message['mid'])
                self.stop_next.discard(message['mid'])
                self.put_back(message['text'])
                self.ran_back(message['mid'])
                if isinstance(result, t3_safety.Refused) and result.kind in ('cold', 'archived'):
                    # Confirmation belongs only to the rejected draft. The user
                    # may have typed more while the guard was running.
                    self.cold, self.sure_at = message['text'], time.monotonic() + SURE
                    self.costs, self.back = result.kind == 'cold', archived
                    self.clash = message.get('clash', self.clash)
                    self.dirty = True
                else:
                    out = ', but the thread is out of the archive now' * bool(message.get('out'))
                    self.say(f'not sent{out}: {result}', 30)
        self.do(run, lambda r: (message.update(tried='unsure') if message.get('tried')
                                and isinstance(r, Uncertain) else None, done(r)))

    def slash(self, text):
        if text == '/help':
            self.help = True
        elif text == '/id':
            self.identify()
        elif text == '/copy':
            self.freeze()
        elif text == '/restart':
            self.ask_restart()
        elif text == '/rewind':
            self.open_back()
        elif text == '/branch':
            self.fork()
        elif text == '/usage':
            self.open_usage()
        elif text.startswith('/mail '):
            words = text.split(None, 2)
            if len(words) < 3 or not self.mail or self.starting:
                self.say('/mail NAME TEXT')
                return
            name, at, host = words[1].rpartition('@') if '@' in words[1] else (words[1], '', '')
            self.recipient = dict(name=name, target=words[1], mid=new_id(),
                                  on='t3' if name.startswith('t3:') else 'pane',
                                  host=host if at and host != self.here() else None)
            self.editor.set(words[2])
            self.mail_send(words[2], self.recipient, command=text)
            return
        else:
            self.running = False
        self.editor.set('')

    def send_now(self):
        """As ctrl-enter in Claude Code: what is queued goes too, and a turn that only writes
        is cut short for it"""
        t, text = self.thread, self.editor.text
        run = t and t.loaded and not self.recipient and not self.starting and t.active()
        if not run or not self.reads_now() or is_command(text) or self.in_shell():
            self.submit()
            return
        self.eager.update((mid, None) for mid in self.for_this_turn())
        said = self.said(run)
        # Stopped before the agent has read what started it, a turn takes that message with it
        begun = run['status'] == 'running' and (
            said or time.time() - epoch(run.get('startedAt')) > 1)
        writing = begun and not any(i.get('status') == 'running' and i['type'] not in WRITING
                                    for i in said)
        if text.strip():
            self.submit(later=writing)
            if writing and self.sending:
                self.eager.setdefault(self.sending[-1]['mid'])
        if writing and self.eager and (t.queued() or self.coming()):
            eager = self.eager
            self.interrupt(hold=False)
            self.eager = eager
            return
        if writing and not text.strip() and any(
                i['type'] == 'user_message' and i.get('status') == 'pending' and
                i.get('runId') == run['id'] for i in t.turnItems.values()):
            # Cut now, no turn would follow to answer it
            self.say('it has your message and reads it next · esc stops the turn')
        self.hurry()

    def said(self, run):
        """What the agent has done in a turn"""
        return [i for i in self.thread.turnItems.values() if i.get('runId') == run['id'] and
                i['type'] not in NOT_ITS_OWN and
                i.get('title') not in ('Preparing workspace', 'Workspace ready')]

    def interrupt(self, hold=True):
        if self.subagent():
            self.stop_subagent()
            return
        t = self.thread
        run = t.active()
        if t.pending() and time.time() > self.stop_until:
            self.stop_until = time.time() + 2
            self.say('esc again stops the turn' + '; tab answers it' * (not self.focus), 2)
            return
        self.stopping, self.stop_next = run['id'], set()
        self.eager, self.behind = {}, {}

        def done(result):
            if isinstance(result, Exception):
                self.stopping = None
                self.say(f'could not stop it: {result}')
        going = [m for m in self.sending if m['mid'] in self.coming()]
        tid = t.id
        queued = t.queued() or self.coming() - {m['mid'] for m in going}

        def stop():
            # Jobs run in order: one still on its way is in T3's queue by now, unless refused
            held = hold and (queued or any(m.get('tried') for m in going))
            return self.client.command('run.interrupt', threadId=tid, runId=run['id'],
                                       reason='Stopped in the terminal',
                                       **({'holdQueue': True} if held else {}))
        self.do(stop, done)

    def after_stop(self, run):
        """What the agent surely has not had comes back. It is never sent again unasked: on a
        slow machine it may have come through all the same"""
        t, given = self.thread, self.unsure(run)
        if given is None:
            return
        self.stopped = None
        # Not t.sid(), which is the next turn's by now
        at = t.providerThreads.get(run.get('providerThreadId')) or {}
        sid = (at.get('nativeThreadRef') or {}).get('nativeId')
        if (at.get('driver') or 'claudeAgent') != 'claudeAgent':
            given = [g for g in given if g[1] is None]

        def done(texts):
            if self.thread is t and texts and not isinstance(texts, Exception):
                self.give_back('\n'.join(map(self.words_back, texts)))
        if given:
            self.list_do(lambda: t3_link.unread(sid, given), done)

    def unsure(self, run):
        """What a stopped turn was given and may not have had, as text and time, no time if it
        surely has not. None while T3 has yet to say. Codex is only asked for the sure ones"""
        if run.get('status') != 'interrupted':
            return []
        t = self.thread
        again = {r.get('userMessageId') for r in t.runs.values() if r['status'] != 'cancelled'}
        steers = sorted((i for i in t.turnItems.values() if i['type'] == 'user_message' and
                         i.get('runId') == run['id'] and i.get('messageId') not in again and
                         'steer' in (i.get('inputIntent') or '')), key=lambda i: i['ordinal'])
        if any(i.get('status') == 'pending' for i in steers):
            return None
        mids = [i['messageId'] for i in steers if i.get('status') == 'cancelled']
        if not run.get('startedAt') or not self.said(run):
            mids.insert(0, run.get('userMessageId'))
        return [(m['text'], epoch(m.get('createdAt')) if run.get('startedAt') else None)
                for m in map(t.messages.get, mids) if m and not from_agent(m) and
                not m.get('attachments') and (m.get('text') or '').strip() and
                not (run.get('startedAt') and is_command(m['text']))]

    def give_back(self, text):
        if self.editor.text or self.before or self.recipient or self.from_history():
            self.clear(text)
            self.say('stopped before it was read · up brings it back')
        else:
            self.editor.set(text)
            self.say('stopped before it was read: it is back in the box')

    def coming(self):
        """Messages T3 was given and has not made a turn of yet, nor given to one"""
        self.given -= {r.get('userMessageId') for r in self.thread.runs.values()}
        self.given -= self.steered()
        return self.given

    def steered(self):
        """Messages a running turn was given. The turn they had in the queue counts as cancelled"""
        return {i.get('messageId') for i in self.thread.turnItems.values()
                if 'steer' in (i.get('inputIntent') or '')}

    def stop_what_starts(self):
        run = self.thread.active()
        if run and run.get('userMessageId') in self.stop_next and not self.stopping:
            self.interrupt()

    def queued_by_me(self, thread=None):
        """Queued turns with their messages, but no agent's"""
        t = thread or self.thread
        rows = [(run, t.messages.get(run['userMessageId']) or {}) for run in t.queued()]
        return [(run, m) for run, m in rows if m and not from_agent(m)]

    def to_edit(self, thread=None):
        """Those that fit in a box: a file attached in T3's own app would be lost"""
        return [(run, m) for run, m in self.queued_by_me(thread) if not self.subagent()
                and all(a.get('type') == 'image' for a in m.get('attachments') or [])]

    def take_back(self, rows=None):
        """As up in Claude Code: all that I queued, a line each, ahead of the draft"""
        t, tid = self.thread, self.thread.id
        if self.taking is not None or self.image_fetching:
            return True
        if rows is None and t.active() and any(not m['now'] or not self.reads_now()
                                               for m in self.sending):
            # Jobs run in order: T3 has it by then, and the screen may not know yet
            def look():
                now = Thread(tid)
                now.apply(self.client.projection(tid))
                return self.to_edit(now)
            self.do(look, lambda r: self.thread is t and self.take_back(
                self.to_edit() if isinstance(r, Exception) else r))
            return True
        rows = self.to_edit() if rows is None else rows
        if not rows:
            return False
        if any(m.get('attachments') for _, m in rows):
            self.fetch_back(rows)
            return True
        # On disk before T3 lets go of it: settle() finds it there if this window ends now
        self.taking = [dict(run=run['id'], mid=run['userMessageId'], text=m['text'])
                       for run, m in rows]
        self.save()

        # The newest first: a turn that ends meanwhile then starts the oldest, as it would have
        todo, got, refused = [dict(q, cid=new_id('cc-t3-ui:')) for q in self.taking[::-1]], [], []

        def run():
            while todo:
                q = todo[0]
                try:
                    self.client.command('queued-run.cancel', q['cid'], threadId=tid, runId=q['run'])
                    got.insert(0, q['text'])
                except T3Error as error:
                    if isinstance(error, Uncertain) or q.get('asked') and isinstance(error, Unsent):
                        q['asked'] = True
                        raise
                    refused.append(error)
                todo.pop(0)

        def done(result):
            if self.thread is not t:
                return  # its own record has it
            if todo and todo[0].get('asked'):
                # T3 may have let go of it. The same command again gets the answer that was lost
                self.ask_again = ask
                if self.client.link_up.is_set():
                    ask()
                return
            self.taking = None
            if refused or isinstance(result, Exception):
                self.say(f'not taken back: {refused[-1] if refused else result}')
            if got:
                self.to_box(got)
                self.taken = self.editor.text

        def ask():
            self.ask_again = None
            self.do(run, done)
        ask()
        return True

    def to_box(self, texts):
        """A line each, ahead of the draft, where the cursor keeps its place"""
        if self.from_history():
            self.go_back()
        e, text = self.editor, '\n'.join(map(self.words_back, texts))
        if e.text.strip():
            e.set(f'{text}\n{e.text}', len(text) + 1 + e.place)
        else:
            e.set(text)

    # questions

    def ask(self):
        """The oldest open question as (request, item, questions)"""
        for request, item in self.thread.pending() if self.thread else []:
            capable = (request.get('responseCapability') or {}).get('type') != 'not_resumable'
            if request['kind'] == 'user_input' and item.get('questions') and capable:
                return request, item, item['questions']
            if request['kind'] in APPROVAL_KINDS and capable:
                options = [{'label': o['label'], 'value': o['decision'],
                            'description': o.get('warning') or ''} for o in item.get('options') or []
                           ] or [{'label': b, 'value': a, 'description': ''} for a, b in APPROVALS]
                # T3 has the refusals first. Here 1 allows once, whoever asks
                options.sort(key=lambda o: (o['value'] in REFUSALS,
                                            o['value'] not in ('accept', 'decline')))
                words = self.approving(request, item)
                # T3 refuses words with anything but this, and without the flag
                able = (request.get('responseCapability') or {}).get('supportsFeedback')
                told = next((i for i, o in enumerate(options)
                             if able and o['value'] == 'decline'), None)
                return request, item, [{'id': None, 'question': words, 'options': options,
                                        'allowCustomAnswer': False, 'told': told}]
            return request, item, None
        return None

    def approving(self, request, item):
        """What is being allowed, whole. T3's own words can come after the question, or be
        less than the command, which is the tool's item"""
        hooks = item.get('pushHooks')
        if hooks:
            # T3's sentence has the same, all in one line and its commands escaped
            return '\n'.join([
                "Run this repository's push hooks?", '', f"Branch: {clean(hooks['branch'])}",
                *(f'Hook file: {clean(name)}' for name in hooks['files']),
                *(f"Configured hook {clean(c['name'])}: {clean(c['command'], raw=True)}"
                  for c in hooks['commands'])])
        said = clean(item.get('prompt') or item.get('reason'), raw=True).strip()
        if request['kind'] == 'mcp-elicitation':
            # T3 names the tool, not the call. With two of it at once nothing says which
            calls = [i for i in self.thread.turnItems.values() if i['type'] == 'dynamic_tool' and
                     i['status'] == 'running' and i.get('runId') == item.get('runId') and
                     i.get('toolName') in [f'{item.get("appName")}.{word}'
                                           for word in re.findall('"([^"]+)"', said)]]
            given = calls[0].get('input') if len(calls) == 1 else {}
            given = given if isinstance(given, dict) else {}
            return '\n'.join([said or 'It asks to go on', *[''] * bool(given), *(
                f'{clean(k)}: {clean(v if isinstance(v, str) else json.dumps(v), raw=True)}'
                .replace('\n', '\n  ')  # no line of a value passes for another argument
                for k, v in given.items())])
        ref = (request.get('nativeRequestRef') or {}).get('nativeId')
        tool = next((i for i in self.thread.turnItems.values() if ref and
                     i['type'] in ('command_execution', 'file_change') and
                     (i.get('nativeItemRef') or {}).get('nativeId') == ref), {})
        if tool.get('type') == 'file_change':
            # Codex tells T3 the change before it asks, Claude only once it is done
            diff = clean(self.whole(tool).get('diffStr'), raw=True).strip('\n')
            return f'{said}\n\n{diff}' if diff else said or request['kind']
        command = clean(tool.get('input'), raw=True).strip()
        if command in said:
            return said or request['kind']
        cut = said.rstrip('. …')
        return command if command.startswith(cut) else f'{said}\n\n{command}'

    @staticmethod
    def elsewhere(request):
        """Why it cannot be answered here, and where it can"""
        able = request.get('responseCapability') or {}
        if able.get('type') == 'not_resumable':
            why = ' '.join(clean(able.get('reason') or 'its session is gone').split())
            return f'This can no longer be answered, esc stops the turn: {why}'
        return "Open this thread in T3's own app to answer this one"

    def attend(self, now, typing=False):
        """A question gets the keyboard by itself, as in Claude Code: never over a draft, and
        never from under fingers still typing. typing: keys are waiting to be read"""
        ask = self.ask() if self.thread and self.thread.loaded else None
        rid = ask[0]['id'] if ask else None
        if rid != self.asked_at[0]:
            self.asked_at = rid, now
        if (ask and ask[2] and not typing and self.may_attend() and
                now - max(self.asked_at[1], self.last_key) >= QUIET):
            self.enter_focus()
            self.dirty = True

    def may_attend(self):
        return not (self.outside or self.focus or self.editor.text or self.waved == self.asked_at[0] or
                    self.for_its_parent() or
                    self.recipient or self.picker or self.help or self.usage or self.panel or self.search or
                    self.seek or self.show_mail or self.review or self.posting or self.starting or self.sel or
                    self.frozen is not None or self.identity is not None or
                    self.addressing is not None)

    def enter_focus(self):
        ask = self.ask()
        if not ask:
            return
        if not ask[2]:
            self.say(self.elsewhere(ask[0]))
            return
        rid = ask[0]['id']
        self.asked_in[rid] = self.thread.id
        self.focus = self.forms.get(rid) or {
            'id': rid, 'index': 0, 'at': 0, 'marked': set(), 'answers': {}, 'places': {},
            'sent': False}
        self.focus.update(typing=None, typed=('', 0))
        # Not a permission: it has to start at its first option each time
        if ask[2][0]['id'] is not None:
            self.forms[rid] = self.focus
        self.move_to(self.focus['at'])
        self.waved = None
        self.follow = True

    def asked_now(self):
        """The question in front, None on the page that sends a form"""
        questions = self.ask()[2]
        i = self.focus['index']
        return questions[i] if i < len(questions) else None

    @staticmethod
    def custom(q):
        """Where the answer in words is, None without one"""
        return None if q.get('allowCustomAnswer') is False else len(q['options'])

    def choice_count(self, q):
        if not q:
            return 2
        return len(q['options']) + (self.custom(q) is not None) + bool(q.get('multiSelect'))

    def move_to(self, at):
        f, q = self.focus, self.asked_now()
        f['at'] = at % self.choice_count(q)
        half = self.half.get((f['id'], f['index']), '')
        words = q and (f['at'] == self.custom(q) or half.strip() and self.on_told(q))
        f['typing'] = Editor(half) if words else None

    def on_told(self, q):
        """On the Decline that takes words"""
        return bool(q) and q.get('told') is not None and self.focus['at'] == q['told']

    def turn_to(self, index):
        """Another question of the form, as it was left"""
        f, q = self.focus, self.asked_now()
        if q and q.get('multiSelect'):
            picks = self.picks_of(q)
            if picks:
                f['answers'][q['id']] = picks
            else:
                f['answers'].pop(q['id'], None)
        f['places'][f['index']] = f['at'], f['marked']
        at, marked = f['places'].get(index, (0, set()))
        f.update(index=index, marked=marked, typed=('', 0))
        self.move_to(at)

    def picks_of(self, q):
        f = self.focus
        words = self.half.get((f['id'], f['index']), '').strip()
        return [o.get('value') or o['label'] for i, o in enumerate(q['options'])
                if i in f['marked']] + ([words] if words else [])

    def leave_focus(self, kind, value):
        """It was a message after all, with what was typed so far"""
        f, self.focus, e = self.focus, None, self.editor
        e.to_end()
        early, when = f['typed']
        early = early if time.monotonic() - when < 1 else ''
        if early or e.text:
            e.insert(early)
            e.put(value) if kind == 'paste' else e.insert(value)
        else:
            self.key(kind, value)

    def focus_key(self, kind, value):
        """True when the key was the question's"""
        f, ask, e = self.focus, self.ask(), self.editor
        if f['sent']:
            if kind in ('text', 'paste'):
                e.to_end()
                e.put(value) if kind == 'paste' else e.insert(value)
            elif value not in ('enter', 'tab', 'esc'):
                return False
            return True
        place = f['id'], f['index']
        if not ask or ask[0]['id'] != f['id']:
            # Enter was meant for a question that is gone, so it sends nothing either
            half, self.focus = self.half.pop(place, ''), None
            e.to_end()
            e.insert(half + value * (kind == 'text'))
            if kind == 'paste':
                e.put(value)
            return True
        q, many = self.asked_now(), len(ask[2]) > 1
        if kind == 'key' and value in ('m-enter', 's-enter', 'c-j', 'c-enter'):
            if not f['typing']:
                return True
            kind, value = 'text', '\n'
        words = kind in ('text', 'paste')
        typing = f['typing']
        if value == 's-tab' or kind == 'key' and value in ('left', 'right') and \
                not (typing and typing.text):
            to = f['index'] + (1 if value == 'right' else -1)
            if many and 0 <= to <= len(ask[2]):
                self.turn_to(to)
        elif value == 'tab' and self.on_told(q) and not typing:
            f['typing'] = Editor('')
        elif value == 'tab':
            self.waved, self.focus = f['id'], None
        elif value == 'esc':
            if e.text:
                self.focus = None
            elif self.thread.active() and not self.stopping:
                self.interrupt()
        elif kind == 'key' and value in ('up', 'down'):
            step = 1 if value == 'down' else -1
            if not (typing and typing.vertical(step, max(self.size[1] - self.inset - 8, 1))):
                self.move_to(f['at'] + step)
        elif value == 'enter':
            if self.sees_choice():
                self.take_choice(q)
        elif typing:
            if words:
                typing.insert(value)
            elif value == 'c-c' and typing.text:
                self.clear(typing.text)  # up in the box has it, as what is cleared there
                typing.set('')
            elif value == 'c-d' and not typing.text or not typing.key(value):
                return False
            self.half[place] = typing.text
        elif kind == 'text' and value and not value.strip('jk'):
            self.maybe_words(value)
            self.move_to(f['at'] + value.count('j') - value.count('k'))
        elif kind == 'text' and value == ' ' and q and q.get('multiSelect'):
            self.maybe_words(value)
            if self.sees_choice():
                self.take_choice(q)
        elif kind == 'text' and len(value) == 1 and value in '123456789' and \
                int(value) <= self.choice_count(q) - bool(q and q.get('multiSelect')):
            if e.text:
                # Reached with tab over a draft: 2 may be the start of more words
                self.maybe_words(value)
                self.move_to(int(value) - 1)
            else:
                self.digit(q, int(value) - 1)
        elif kind == 'text' and value in tuple(' 0123456789') and not e.text and \
                time.monotonic() - f['typed'][1] >= 1:
            pass
        elif words:
            self.leave_focus(kind, value)
        else:
            return False
        return True

    def maybe_words(self, value):
        """A key that did something here, and may yet be the first of a message"""
        f, now = self.focus, time.monotonic()
        early, when = f['typed']
        f['typed'] = (early if now - when < 1 else '') + value, now

    def digit(self, q, at):
        f, was = self.focus, self.focus['at']
        self.move_to(at)
        if f['typing'] or not self.sees_choice():
            return
        self.take_choice(q)
        if q and q.get('multiSelect'):
            self.move_to(was)

    def take_choice(self, q):
        """Enter on the choice in front"""
        f, at = self.focus, self.focus['at']
        if not q:
            if at:
                self.stop_until = time.time() + 2
                self.interrupt()
            else:
                self.send_answers()
        elif q.get('multiSelect'):
            if at < len(q['options']):
                f['marked'] ^= {at}
            elif at == self.custom(q):
                self.move_to(at + 1)
            else:
                picks, least = self.picks_of(q), q.get('minSelections') or 1
                if len(picks) < least:
                    self.say(f'choose at least {least}')
                else:
                    self.answer(q, picks)
        elif f['typing'] and self.on_told(q):
            said = f['typing'].text.strip()
            self.reply(decision='decline', **({'feedback': said} if said else {}))
        elif f['typing']:
            if f['typing'].text.strip():
                self.answer(q, f['typing'].text)
        else:
            self.answer(q, q['options'][at].get('value') or q['options'][at]['label'])

    def sees_choice(self):
        """Drawn again to know: tab and enter can come before the next paint"""
        h, w = self.size
        self.choice_y = None
        self.frame(h, w)
        if self.choice_y is not None and self.choice_y < h - 1 and self.choice_whole:
            return True
        self.say('This window is too small to show the choice · make it larger to answer')
        return False

    def answer(self, q, value):
        f = self.focus
        if q['id'] is None:
            if self.unread_choice(q, value):
                self.say(UNREAD)
                return
            self.reply(decision=value)
            return
        f['answers'][q['id']] = value
        if len(self.ask()[2]) > 1:
            self.turn_to(f['index'] + 1)
        else:
            self.send_answers()

    def send_answers(self):
        f = self.focus
        for i, q in enumerate(self.ask()[2]):
            if q['id'] not in f['answers']:
                self.turn_to(i)
                self.say('This one has no answer yet')
                return
        self.reply(answers=f['answers'])

    def reply(self, **fields):
        f, t = self.focus, self.thread
        f['sent'] = True
        self.answered.add(f['id'])
        guard, tid = self.guard(True), t.id

        def run():
            guard()
            return self.client.command('runtime-request.respond', threadId=tid, requestId=f['id'],
                                       **fields)

        def done(result):
            if self.focus is f:
                self.focus = None
            if isinstance(result, Exception):
                f['sent'] = False
                self.answered.discard(f['id'])
                self.say(f'not answered: {result}', 20)
        self.do(run, done)

    def changes(self, whole=False):
        from t3_diff import Review
        t = self.thread
        if not t or not t.loaded:
            return
        last = max((r['ordinal'] for r in t.runs.values()
                    if r['status'] == 'completed'), default=0)
        if not last:
            self.say('No completed turn yet')
            return
        start = 0 if whole else last - 1
        self.review_span = whole
        title = 'Folder changed during turn' + (f's 1 to {last}' if whole else f' {last}')
        self.review = review = Review(title + ('   ·   a for last turn' if whole
                                              else '   ·   a for all turns'))

        def done(result):
            if self.review is review:
                review.load(result)
        self.do(lambda: self.client.diff(t.id, start, last), done)

    # Agent mail. Keep recipients out of normal prompt handling and preserve
    # the chosen id until delivery is known. A pane is never sent keystrokes.

    def author(self):
        return dict(kind='t3', id=self.thread.id, name=self.thread.thread['title'])

    def here(self):
        if not self.machine:
            import agent_mail
            self.machine = 'pc' if self.demo else agent_mail.host()
        return self.machine

    def called(self, who):
        """A name as it is typed, with its machine when that is not this one"""
        name = clean(who['name'])
        name = name if who.get('kind') == 'user' else fold(name)
        far = who.get('host') not in (None, '', self.here())
        return f"{name}@{who['host']}" if far else name

    @staticmethod
    def short(row):
        """The tail of a recipient's id. A name typed after /mail has none yet"""
        bare = row['target'].partition('@')[0]
        if bare == row['name']:
            return ''
        return ('t3' if row['on'] == 't3' else row.get('kind') or 'id') + ':' + tail(bare)

    def mail_start(self, query):
        self.addressing, self.candidates = Editor(query), None
        self.mail_index = 0
        editor, tid = self.addressing, self.thread.id

        def fetch():
            import agent_mail
            if self.demo:
                return self.client.recipients(self.shell, tid)
            return agent_mail.recipients(self.shell, but=tid)

        def ready(result):
            if self.addressing is editor:
                if isinstance(result, Exception):
                    self.not_a_name()
                    self.say(f'Cannot list recipients: {result}')
                else:
                    self.candidates = result
                    self.drop_out()
        self.mail_do(fetch, ready)

    def matches(self):
        text = self.addressing.text
        terms = text.casefold().split()
        rows = [r for r in self.candidates or [] if all(
            word in ' '.join((r['name'], '@' + self.called(r), self.short(r), r['target'],
                              r['where'], r['on'])).casefold() for word in terms)]
        return rows + [dict(r, on='file') for r in self.file_rows(text)] \
            if text and not re.search(r'\s', text) else rows

    def drop_out(self):
        """Words after what is no agent's name are a message"""
        if re.search(r'\s', self.addressing.text) and self.candidates is not None and \
                not self.matches():
            self.not_a_name()

    def not_a_name(self):
        """More may have been typed, @src/foo.py fix it, and that goes in the box"""
        text, self.addressing = self.addressing.text, None
        if text:
            self.editor.insert('@' + text)

    def address_key(self, kind, key):
        rows = self.matches()
        if kind == 'key' and key in ('esc', 'c-c'):
            self.not_a_name()
        elif kind == 'text' and key == '@' and not self.addressing.text:
            self.addressing = None
            self.editor.insert('@')
        elif kind in ('text', 'paste'):
            self.addressing.insert(key)
            self.mail_index = 0
            self.drop_out()
        elif key in ('up', 'down'):
            self.mail_index = max(0, min(len(rows)-1,
                                  self.mail_index + (1 if key == 'down' else -1)))
        elif key == 'enter' and rows:
            row = rows[self.mail_index]
            if row['on'] == 'file':
                self.addressing = None
                self.editor.insert(row['put'] + ' ')
                return
            self.recipient = dict(name=row['name'], target=row['target'], on=row['on'],
                                  kind=row.get('kind'), mid=new_id(),
                                  host=row['host'] if row['seen'] else None)
            self.addressing, self.notice = None, ''
            self.cold = None
        elif key == 'backspace' and not self.addressing.text:
            self.addressing = None
        elif kind == 'key':
            self.addressing.key(key)
            self.mail_index = 0

    def addresses(self, w, h):
        rows = self.matches()
        room = max(1, min(h // 3, 7))
        start = max(0, self.mail_index - room + 1)
        out = [f' {BOLD}{MAUVE}Agents and files{RESET}  {DIM}↑ ↓ choose · enter select · esc back{RESET}']
        if not rows:
            out += [f' {DIM}' + ('Finding agents…' if self.candidates is None
                                else 'No matches') + RESET]
        shown = rows[start:start + room]
        agents = [r for r in shown if r['on'] != 'file']
        column = min(max([width(self.called(r)) for r in agents], default=0), max(12, w // 3))
        # Columns only where there is room to spare for them
        ids = max([width(self.short(r)) for r in agents], default=0) if w >= 60 else 0
        vias = 10 if w >= 60 else 0
        for i, r in enumerate(shown, start):
            if r['on'] == 'file':
                out.append(f' {USER_BG + BLUE + "❯" if i == self.mail_index else " "} '
                           f'{TEXT}{fit(r["name"], w - 4)}{RESET}')
                continue
            name = self.called(r)
            if width(name) > column:
                host = name[name.rindex('@'):] if r['seen'] else ''
                name = fit(name.removesuffix(host), column - width(host)) + host
            old = f"{'list ' * (w >= 60)}{age(r['seen'])} old" \
                if r['seen'] and time.time() - r['seen'] > STALE else ''
            # Another machine's state is as old as its list, so it is left out
            place = clean(r['where'] if r['seen'] else f"{r['where']} · {r['state']}")
            cells = [(1, BLUE, self.short(r).ljust(ids)),
                     (2, MAUVE, ('T3 turn' if r['on'] == 't3' else 'Inbox only').ljust(vias)),
                     (0, YELLOW, old), (3, DIM, place)]
            left, kept = w - 4 - column, set()
            for rank, _, text in sorted(cells):
                if text and width(text) + 2 <= left:
                    left -= width(text) + 2
                    kept.add(rank)
            out.append(f' {USER_BG + BLUE + "❯" if i == self.mail_index else " "} '
                       f'{TEXT}{name}{" " * (column - width(name))}' + ''.join(
                           f'  {colour}{text}' for rank, colour, text in cells if rank in kept)
                       + RESET)
        return out

    def to_line(self, w):
        r = self.recipient
        name, short = self.called(r), self.short(r)
        via = 'T3 queued turn' if r['on'] == 't3' else 'inbox, does not wake'
        where = 'on ' + clean(r['host']) if r.get('host') else 'this machine'
        room = w - width(' To ' + '   ') - width(via)
        extras = []
        for text in ('  ' + short if short else '', f' · {where}', ' · esc back'):
            extras.append(text if width(name + text) <= room else '')
            room -= width(extras[-1])
        host = name[name.rindex('@'):] if r.get('host') else ''
        name = fit(name.removesuffix(host), room - width(host)) + host
        return (f' {MAUVE}To {name}{BLUE}{extras[0]}   {DIM}{via}{extras[1]}{extras[2]}{RESET}')

    def mail_send(self, text, address, command=None):
        if not text.strip() or self.posting:
            return
        import agent_mail
        t, me, original = self.thread, self.author(), self.editor.text
        link = agent_mail.Link(self.client, self.shell)
        if address.get('sent') not in (None, text):
            # Other words are another message. `first` is the one that may have arrived
            address.update(first=address['mid'], mid=new_id())
        address.update(sent=text, told=False)
        target, mid, first = address['target'], address['mid'], address.get('first')
        # Persist the exact recipient and message id before the worker starts.
        # A restored addressed draft can safely be retried with the same id.
        self.save()
        self.posting = True
        self.editor.set('')
        self.notice = ''

        def send():
            if self.demo:
                return self.client.sample_mail(me, target, text, mid)
            if first and any(m['id'] == first for m in agent_mail.messages()):
                raise agent_mail.MailError(f'another message already has the id {first}')
            return agent_mail.send(me, target, text, mid=mid, link=link)

        def done(result):
            self.posting = False
            if self.thread is not t:
                return
            if isinstance(result, Exception):
                # A rejected address can be edited as a slash command again.
                # Unknown delivery keeps the original id for a safe retry.
                if command and isinstance(result, agent_mail.MailError):
                    self.recipient = None
                    self.put_back(command)
                else:
                    self.put_back(original)
                if isinstance(result, agent_mail.MailError) and \
                        'already has the id' in str(result):
                    # The next enter is the user's answer to this, so it asks no more
                    address.update(mid=new_id(), sent=None, first=None, told=True)
                    self.save()
                    self.notice = ''
                    return
                self.say(f'not left: {result}', 15)
                return
            self.recipient = None
            self.mail_result = result
            self.next_mail = 0
            # Never what was typed: a known id goes to whoever it first went to
            who, state = self.called(result['to']), result['state']
            if result.get('waiting'):
                self.mail_reasons[result['id']] = result['waiting']
                self.say(f"To {who} · {state}: {result['waiting']}", 12)
            elif result['to']['kind'] == 't3' or result['to'].get('host') != self.here():
                self.say(f'To {who} · {state}', 5)
            else:
                self.say(f"left in {who}'s inbox · {state} · not woken", 5)
            self.save()
        self.mail_do(send, done)

    def poll_mail(self, now):
        if (not self.mail or self.starting or not self.thread or not self.thread.loaded
                or self.polling or now < self.next_mail):
            return
        import agent_mail
        self.polling = True
        thread, me = self.thread, self.author()

        def read():
            if self.demo:
                return self.client.ledger(me), []
            user = dict(kind='user', id='user', host=agent_mail.host())
            return agent_mail.ledger(me), agent_mail.ledger(user)

        def done(result):
            self.polling = False
            self.next_mail = time.monotonic() + 12
            if self.thread is not thread or isinstance(result, Exception):
                return
            history, inbox = result
            self.inbox = inbox
            self.history = history
            if self.mail_result:
                self.mail_result = next((m for m in history if m['id'] ==
                                         self.mail_result['id']), self.mail_result)
                far = self.mail_result['to']['host'] != self.here()
                if self.mail_result['state'] == 'unread' or \
                        far and self.mail_result['state'] != 'read':
                    self.next_mail = time.monotonic() + 3
        self.mail_do(read, done)

    def retry_mail(self):
        import agent_mail
        m = self.retry_target
        if not m or self.retrying or self.demo:
            return
        mid = m['id']
        link = agent_mail.Link(self.client, self.shell)
        allow = self.retry_confirm == mid
        if allow and not self.sure():
            return
        self.retry_confirm = None
        self.retrying = mid
        self.mail_hint = 'Checking delivery…'

        def deliver():
            return agent_mail.deliver(m, allow, link)

        def done(result):
            self.retrying = None
            if isinstance(result, Exception):
                self.mail_reasons[mid] = self.named(result)
                if isinstance(result, t3_safety.Refused) and result.kind == 'cold':
                    if self.show_mail and (self.retry_target or {}).get('id') == mid:
                        self.retry_confirm, self.sure_at = mid, time.monotonic() + SURE
                        self.mail_hint = 'Cold chat · r again reloads it and uses extra quota'
                    else:
                        self.mail_hint = ''
                else:
                    self.mail_hint = self.named(result)
            else:
                self.mail_hint = 'Accepted by T3' if 'accepted' in result else 'Refused'
                self.mail_reasons.pop(mid, None)
                self.next_mail = 0
        self.mail_do(deliver, done)

    def inbox_frame(self, h, w):
        import agent_mail
        title = ' DEMO ' * self.demo + ' Messages · esc back · ↑ ↓ scroll'
        out, ends, retry = [], {}, {}
        # What this thread left for the user is in both
        messages = {m['id']: m for m in self.history + self.inbox}.values()
        for m in sorted(messages, key=lambda m: m['at'], reverse=True):
            mine = self.thread and m['from']['id'] == self.thread.id
            who = m['to'] if mine else m['from']
            short = '' if who['kind'] == 'user' else '  ' + self.copyable(
                f"{who['kind']} id", who['id'], f"{who['kind']}:{tail(who['id'])}")
            note = ' · for you' if not mine and m['to']['kind'] == 'user' else ''
            name = fit(self.called(who), w - 7 - width(short + note))
            state = clean(m['state'])
            head = (f" {MAUVE}{'To' if mine else 'From'} {name}{BLUE}{short}{DIM}{note}")
            if width(f'{head}  {state}') <= w:
                out.append(f'{head}  {state}{RESET}')
            else:
                out += [head + RESET, *(f'  {DIM}{row}{RESET}' for row in wrap(state, w - 4))]
            # Only its own machine may give a T3 thread its message again
            if (m['state'].startswith('waiting') and mine and m['to']['kind'] == 't3' and
                    m['to']['host'] == self.here()):
                retry[len(out)] = m
                reason = clean(self.mail_reasons.get(m['id'], 'Delivery pending'))
                out.append(f' {YELLOW}r retry · {reason}{RESET}')
            out += [aside('  ') + row for row in wrap(tabs(clean(m['text'], raw=True)), w - 4)]
            if m['to']['kind'] == 'user' and m['state'] == 'unread':
                ends[len(out) - 1] = m
            out.append('')
        room = max(1, h-2)
        self.mail_offset = max(0, min(self.mail_offset, len(out)-room))
        self.retry_target = next((m for row, m in retry.items()
                                 if self.mail_offset <= row < self.mail_offset + room), None)
        if self.retry_target and not self.mail_hint:
            title += '   r retry to ' + self.called(self.retry_target['to'])
        if self.mail_hint:
            title = ' ' + clean(self.mail_hint)
        for end, m in ends.items():
            if self.mail_offset <= end < self.mail_offset + room and not self.demo:
                self.mail_do(lambda m=m: agent_mail.receipt(m, 'read', by='user'))
                m['state'] = 'read'
        if self.copied_note():
            title = ' ' + self.copied_note()
        self.show_rows('mail', 2, out, self.mail_offset, room)
        shown = out[self.mail_offset:self.mail_offset + room] or [' No messages yet']
        return [BOLD + title + RESET, RULE + '─'*w + RESET, *shown]

    # keys

    def too_early(self, kind, value):
        """Typed while the thread is still looked for: its own box comes with its draft"""
        if self.thread or self.starting or self.shell.loaded or self.picker or self.panel or \
                self.help or kind == 'wheel':
            return False
        # With words before it neither leaves, and the box can bring back what ctrl-c clears
        if kind == 'key' and value in ('c-c', 'c-d') and self.first_keys[-1:] in (
                [], [('key', 'c-c')]):
            return False
        self.first_keys.append((kind, value))
        return True

    def key(self, kind, value):
        self.dirty, self.touched = True, time.monotonic()
        if kind not in ('wheel', 'press', 'drag', 'release'):
            self.saw(kind, value)
        before, self.last_press = self.last_press, ((kind, value), self.touched)
        self.repeats = before[0] == (kind, value) and self.touched - before[1] < .3
        if kind != 'wheel':
            self.last_key = self.touched
        if kind in ('press', 'drag', 'release'):
            self.pointer(kind, *value)
            return
        if self.too_early(kind, value):
            return
        if self.sel and kind == 'wheel':
            self.sel['scrolled'] = True
        elif self.sel:
            self.unselect()
            self.pressed = None
            if kind == 'key' and value in ('esc', 'c-c'):
                return
        if (self.frozen is not None or self.identity is not None) and kind in ('text', 'paste'):
            # Words are never lost: they end the freeze and go where they would have gone
            self.identity = self.frozen = None
        if kind == 'paste':
            self.help, self.review, self.show_mail = False, None, False
            self.retry_confirm, self.mail_hint = None, ''
        if self.frozen is not None or self.identity is not None:
            if kind == 'key' and value in ('esc', 'c-c', 'm-c'):
                if self.frozen is not None:
                    self.frozen = None
                elif value == 'm-c':
                    self.freeze()
                else:
                    self.identity = None
            elif self.frozen is None and kind == 'wheel':
                self.id_scroll += 3 * value
            elif self.frozen is None and kind == 'key':
                step = max(1, self.size[0] - 3)
                self.id_scroll += {'up': -1, 'down': 1, 'pgup': -step,
                                   'pgdn': step}.get(value, 0)
            return
        if self.back_key(kind, value) or self.usage_key(kind, value):
            return
        if (kind, value) == ('key', 'm-c'):
            self.freeze()
            return
        if (kind, value) == ('key', 'c-v') and not (self.help or self.review or self.show_mail):
            self.take_image()
            return
        if kind == 'paste' and self.image_box():
            value = self.dropped(value)
        if self.posting:
            # Keep the terminal responsive while delivery is pending.
            if kind == 'wheel' or value in ('pgup', 'pgdn'):
                self.scroll(3 * value if kind == 'wheel' else
                            (self.size[0] // 2) * (1 if value == 'pgdn' else -1))
            elif kind == 'key' and value == 'c-c':
                self.clear_or_leave()
            elif kind == 'key' and value == 'c-d':
                if not self.editor.text:
                    self.running = False
            elif self.editor.take(kind, value, self.key):
                pass
            elif kind in ('text', 'paste'):
                self.editor.insert(value)
            elif value in ('c-j', 's-enter', 'm-enter'):
                self.editor.insert('\n')
            elif kind == 'key':
                self.editor.key(value)
            return
        if self.help_key(kind, value):
            return
        if self.edit_key(kind, value) or self.dial_key(kind, value):
            return
        if self.panel:
            if not self.too_soon(kind, value):
                self.panel_key(kind, value)
            return
        if self.addressing is not None:
            self.address_key(kind, value)
            return
        if self.search:
            self.search_key(kind, value)
            return
        if self.show_mail:
            if kind == 'text' and value == 'r':
                self.retry_mail()
                return
            self.retry_confirm, self.mail_hint = None, ''
            if value in ('esc', 'c-i', 'q', 'c-c', 'c-n'):
                self.show_mail = False
            elif kind == 'wheel':
                self.mail_offset += value * 3
            else:
                self.mail_offset += {'up': -1, 'down': 1, 'pgup': -10, 'pgdn': 10}.get(value, 0)
            return
        if self.review:
            if value in ('esc', 'c-t', 'q', 'c-c'):
                self.review = None
            elif value == 'a':
                self.changes(not self.review_span)
            else:
                self.review.key(kind, value)
            return
        if (kind, value) == ('key', 'c-l'):
            self.screen = []
            return
        if self.picker:
            self.picker_key(kind, value)
            return
        if self.seek_key(kind, value):
            return
        if self.ask_page and (kind == 'wheel' or value in ('pgup', 'pgdn')):
            self.ask_top += min(3, self.ask_page) * value if kind == 'wheel' else \
                self.ask_page * (1 if value == 'pgdn' else -1)
            return
        if kind == 'wheel':
            self.scroll(3 * value)
            return
        if value in ('pgup', 'pgdn'):
            self.scroll((self.size[0] // 2) * (1 if value == 'pgdn' else -1))
            return
        if value == 'esc' and self.early:
            self.early, self.notice = None, ''
            return
        if self.focus and (kind, value) == ('key', 'esc') and self.stop_command():
            return
        if self.focus and self.focus_key(kind, value):
            return
        if self.list_key(kind, value):
            return
        e, empty = self.editor, not self.editor.text
        if self.too_soon(kind, value):
            return
        if kind == 'key' and value in ('tab', 'right') and self.take_guess():
            return
        if e.take(kind, value, self.key):
            if (kind, value) == ('key', 'esc'):
                self.vims_esc()
            return
        if self.bang_key(kind, value):
            return
        if self.recipient:
            if kind == 'key' and value in ('esc', 'c-c'):
                self.recipient = None
                self.say('Back to this thread · text kept', 2)
                return
            if kind == 'key' and value not in ('enter', 'm-enter', 's-enter', 'c-j', 'c-enter'):
                e.key(value)
                return
        elif self.mail and self.thread and self.thread.loaded and not self.starting and \
                not self.subagent():
            if empty and kind == 'text' and value.startswith('@'):
                self.mail_start(value[1:])
                return
            if kind == 'key' and value == 'c-n':
                self.show_mail = True
                self.next_mail = self.mail_offset = 0
                return
        if kind in ('text', 'paste'):
            e.insert(value)
        elif empty and value in ('home', 'end'):
            self.follow, self.top = value == 'end', (0, 0)
            self.unseen, self.page_top, self.scrolled = 0, None, True
        elif value == 'enter':
            self.submit()
        elif value == 'c-enter':
            self.send_now()
        elif value == 'c-s' and time.monotonic() - self.crossed < 1:
            # Claude Code's other send now, and what WezTerm sends for ctrl-enter on Windows
            self.crossed, self.sidebar = 0, not self.sidebar
            self.send_now()
        elif value == 'c-s':
            self.put_aside()
        elif value in ('m-enter', 's-enter', 'c-j'):
            e.insert('\n')
        elif value == 's-tab':
            if self.thread:
                self.toggle_plan()
        elif value == 'esc' and self.from_history():
            self.go_back()
        elif value == 'esc' and self.starting:
            self.abandon()
        elif value == 'esc':
            if self.subagent():
                self.stop_subagent()
            elif self.thread and self.thread.active() and not self.stopping:
                self.interrupt()
            elif self.thread and self.coming():
                self.stop_next = set(self.given)
                self.say('Stops as soon as it starts')
            else:
                self.idle_esc()
        elif value == 'tab' and self.starting:
            text = self.editor.text
            if self.before.strip():  # the draft an earlier message hid
                self.unsent = '\n'.join(filter(None, (self.unsent, self.before)))
                self.recall, self.before = None, ''
            self.open_panel('new', text)
        elif value == 'tab' and e.text.strip() and self.thread and self.reads_now():
            e.to_end()  # Enter leaves vim in INSERT too
            self.submit(later=True)
        elif value == 'tab':
            self.enter_focus()
        elif value == 'c-o':
            self.expanded, self.turned = not self.expanded, set()
            self.cache = {}
        elif value == 'c-t':
            self.changes()
        elif value == 'c-g':
            up = self.back_to()
            if up or self.previous and (self.previous in self.shell.threads or
                                        self.previous in self.archive.threads):
                self.open(up or self.previous)
            else:
                other = next((t for t in self.shell.rows() if self.thread and
                              t['id'] != self.thread.id), None)
                if other:
                    self.open(other['id'])
                else:
                    self.say('No previous thread here')
        elif value == 'c-r':
            self.start_search()
        elif value == 'c-x':
            self.crossed, self.sidebar = time.monotonic(), not self.sidebar
        elif value == 'c-p':
            self.open_picker()
        elif value == 'm-q':
            if self.thread and any(r.get('queueHeld') for r in self.thread.queued()) and \
                    not self.only_reads():
                self.send_held()
        elif value == 'c-c':
            self.clear_or_leave()
        elif value == 'c-d' and empty:
            self.running = False
        elif value in ('up', 'down'):
            self.vertical(value)
        else:
            e.key(value)

    def too_soon(self, kind, value):
        if kind != 'key' or value not in ('enter', 'c-enter', 'tab') or \
                self.touched >= self.brought:
            return False
        self.brought = self.touched + SURE  # one held down goes on
        self.say('This has only just come here: again to send it')
        return True

    def open_picker(self):
        self.backdrop = self.screen.copy()
        self.picker = True
        self.filter.set('')
        self.picked, self.marked = self.first_pick(), None

    def from_history(self):
        return self.recall is not None and self.editor.text == self.recalled

    def from_queue(self):
        return self.taken is not None and self.editor.text == self.taken

    def clear_or_leave(self):
        if self.editor.text:
            self.editor.killed = self.editor.raw
            changed = not self.from_history()
            self.clear(self.before)  # the draft an earlier message hid
            if changed:
                self.clear(self.editor.text)
            self.editor.set('')
            self.leave_until = 0
            self.recall, self.before = None, ''
        elif time.time() < self.leave_until:
            self.running = False
        else:
            self.leave_until = time.time() + 2
            self.say('ctrl-c again detaches · the agent keeps running in T3', 2)

    # what is in the box, and what was: nothing typed is ever only on the screen

    def sent(self):
        return [i['text'] for i in self.thread.items()
                if i['type'] == 'user_message' and not from_agent(i)]

    def earlier(self):
        """What was sent, and between it what was cleared unsent, oldest first"""
        rows, ran = self.typed_before()
        rows += [(i, 0, text) for i, text in self.cleared] + ran
        return [text for *_, text in sorted(rows, key=lambda r: r[:2])]

    def clear(self, text):
        """Up gives it back first"""
        if text.strip():
            self.cleared = [*self.cleared, [self.given_count(), text]][-20:]

    def given_count(self):
        return len(self.sent()) + len(self.queued_by_me())

    def cleared_last(self):
        """Nothing was sent or queued since: up gives it back before anything else"""
        return bool(self.cleared) and self.cleared[-1][0] >= self.given_count()

    def go_back(self):
        self.editor.set(self.before)
        self.recall, self.before = None, ''

    def lay_by(self):
        """An earlier message is being sent or edited, so the draft it hid goes with the rest"""
        self.clear(self.before)
        self.recall, self.before = None, ''

    def put_aside(self):
        text = self.editor.text
        if text.strip() or self.stash:
            self.lay_by()
            self.editor.set(self.stash)
            self.stash = text if text.strip() else ''

    def vertical(self, name):
        e, step = self.editor, 1 if name == 'down' else -1
        recalled = self.from_history()
        if self.recall is not None and not recalled:
            self.lay_by()
        if not recalled and e.vertical(step, self.size[1] - self.inset - 4) or not self.thread:
            return
        if not recalled:
            if step > 0:
                return
            if not self.cleared_last() and self.take_back():
                return
        rows = self.earlier()
        if not recalled:
            if not rows:
                return
            self.before, self.recall = e.text, len(rows)
        self.recall = max(self.recall + step, 0)
        if self.recall >= len(rows):
            self.go_back()
        else:
            self.recalled = self.with_images(rows[self.recall])
            e.set(self.recalled)

    def picks(self):
        """The threads, after a None that stands for a new one"""
        words = ' '.join(self.filter.text.lower().split())
        new = [None] if 'new thread'.startswith(words) and self.shell.loaded else []
        return new + self.with_family(self.shell.rows(self.filter.text), self.filter.text) + \
            self.far_matches(self.filter.text) + self.further()

    def first_pick(self):
        rows = self.picks()
        return int(len(rows) > 1 and rows[0] is None)

    def picker_key(self, kind, value):
        self.ask_anew()
        rows = self.picks()
        there = self.keep_mark(rows)
        if kind in ('text', 'paste'):
            self.filter.insert(flat(value))
            self.picked, self.marked = self.first_pick(), None
        elif kind == 'wheel' or value in ('up', 'down', 'pgup', 'pgdn'):
            step = {'up': -1, 'down': 1, 'pgup': -10, 'pgdn': 10}.get(value, value)
            self.picked = max(0, min(self.picked + step, len(rows) - 1))
            self.marked = (rows[self.picked] or {}).get('id') if rows else None
        elif value == 'enter' and not there:
            self.marked = None
            self.say('That thread has left the list', 3)
        elif value == 'enter' and rows:
            row = rows[self.picked]
            if row and row.get('far'):
                self.open_far(row)
            elif row:
                self.open(row['id'])
            else:
                self.open_panel('new')
        elif value in ('esc', 'c-p', 'c-c', 'c-d'):
            if self.thread and value != 'c-d':
                self.picker = False
            elif value == 'c-c' and self.filter.text:
                self.filter.set('')
                self.picked, self.marked = self.first_pick(), None
            elif value == 'c-c' and time.time() >= self.leave_until:
                self.leave_until = time.time() + 2
                self.say('ctrl-c again closes this window', 2)
            elif value != 'c-p':
                self.running = False
        else:
            self.filter.key(value)
            self.picked, self.marked = self.first_pick(), None

    # the history: only what is on screen is ever drawn

    def lines(self, items, i, limit):
        if self.today != (today := time.localtime().tm_yday):  # yesterday's get their day
            self.today = today
            self.cache.clear()
        item = self.followed(items[i])
        expanded = self.opened_up(item)
        sending = not expanded and message_out(item)
        if item.get('outputOmitted') and (
                expanded or sending and (item.get('status') == 'failed' or result_tells(item))):
            item = self.whole(item)
        kept = self.cache.get(item['id'])
        # Updates replace the whole item, so the same object is the same text
        if kept and kept[0] is item and kept[1] == limit:
            return kept[2]
        try:
            last = self.partial if i == len(items) - 1 else None
            to = message_out(item) if item['type'] == 'dynamic_tool' else None
            child = to and self.thread.native_subagent(to[0])
            told = dict(item, text=shortened(item.get('text'))) if not expanded and \
                item['type'] == 'user_message' and not from_agent(item) else item
            out = self.ran_lines(item, limit) or draw(
                dict(item, subagent=child) if child else told, limit, expanded, last,
                self.accent(), self.hue)
            message = self.thread.messages.get(item.get('messageId')) or {}
            out = timed(item, out, limit, message.get('createdAt'))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            out = [f'{FAINT}({clean(item.get("type"))}: not shown, see T3){RESET}']
        if out and not self.compact(item):
            out = [*out, '']
            if i and self.compact(items[i - 1]):
                out.insert(0, '')
        self.cache[item['id']] = (item, limit, out)
        return out

    def opened_up(self, item):
        return self.expanded != (item['id'] in self.turned)

    def compact(self, item):
        """Tools stand close together, what somebody said does not"""
        return item['type'] in ('command_execution', 'file_change', 'file_search', 'subagent') and \
            (self.opened_up(item) or not message_out(item))

    def whole(self, item):
        """T3 leaves tool output out of the stream. Fetched once a version, when looked at"""
        key, t = (item['id'], item.get('updatedAt')), self.thread
        if key not in self.bodies and not self.no_fetching:
            self.bodies[key] = None

            def done(result):
                self.scrolled = self.scrolled or item['id'] in self.turned
                if isinstance(result, Exception):
                    self.say(f'no output from T3: {result}')
                else:
                    self.bodies[key] = (result or {}).get('item')
            self.do(lambda: self.client.call('orchestration.getTurnItem', {
                'threadId': item.get('threadId') or t.id, 'itemId': item['id']}), done)
        return self.bodies.get(key) or item

    def window(self, items, height, limit):
        if height < 1:
            return []
        self.rewrap(items, limit)
        scrolled, self.scrolled, self.page_top = self.scrolled, False, None
        if not self.follow:
            i, off = self.locate(items)
            out, start = [], (i, off)
            while i < len(items) and len(out) < height:
                rows = self.lines(items, i, limit)
                off = min(off, max(len(rows) - 1, 0)) if (i, off) == start else 0
                out += rows[off:]
                i += 1
            if len(out) > height or len(out) == height and not (scrolled and i == len(items)):
                return out[:height]
            # A larger window shows the end too. The place is kept for when it is smaller again
            self.follow, self.unseen = scrolled, 0
        out, i = [], len(items)
        while i and len(out) < height:
            i -= 1
            out = self.lines(items, i, limit) + out
        off = max(len(out) - height, 0)
        if items and self.follow:
            self.top = (items[i]['id'], off)
        elif items:
            self.page_top = (items[i]['id'], off)
        return out[off:]

    def rewrap(self, items, limit):
        """The same text stays at the top when the width changes. What was there first is
        kept while nobody scrolls, or a window dragged wider would creep back line by line"""
        tid = self.thread.id
        old, self.widths[tid] = self.widths.get(tid), limit
        if self.follow or not items or old in (None, limit):
            return
        i, off = self.locate(items)
        if not off:
            return
        kept = self.kept_place
        before = kept[1] if kept and kept[0] == (tid, self.top) else \
            sum(map(letters, self.lines(items, i, old)[:off]))
        self.top = items[i]['id'], row_after(
            map(letters, self.lines(items, i, limit)), before)
        self.kept_place = (tid, self.top), before

    def rows_shown(self, items, height, limit):
        """(item, row in it) of what window() has just drawn"""
        i, off = self.locate(items, self.page_top)
        out = []
        while i < len(items) and len(out) < height:
            count = len(self.lines(items, i, limit))
            off = min(off, max(count - 1, 0)) if not out else 0
            out += [(items[i]['id'], n) for n in range(off, count)]
            i += 1
        return out[:height]

    def show_rows(self, view, y, rows, start, height, x=0):
        self.doc = rows
        self.body = dict(view=view, y=y, x=x, height=height,
                         rows=list(range(start, min(start + height, len(rows)))))

    def scroll_view(self, view, n):
        if view == 'id':
            self.id_scroll += n
        elif view == 'mail':
            self.mail_offset += n
        elif view == 'diff':
            self.review.key('wheel', n / 3)
        else:
            self.scroll(n)

    def locate(self, items, place=None):
        where, off = place or self.top
        if isinstance(where, int):
            return min(where, max(len(items) - 1, 0)), off
        for i, item in enumerate(items):
            if item['id'] == where:
                return i, off
        if where.startswith('queued:'):
            # Its turn has started, so it has an id of its own now, or it was taken back
            run = where.removeprefix('queued:')
            return next(((i, off) for i, item in enumerate(items) if item.get('runId') == run and
                         item['type'] == 'user_message'), (max(len(items) - 1, 0), 0))
        return 0, 0

    def queued_sender(self, message):
        # Direct T3 messages can have a sender ID without a [from ...] prefix.
        row = self.shell.threads.get(message.get('senderThreadId')) or {}
        return ' '.join(clean(row.get('title')).split())

    def chat_items(self):
        """Ctrl-O lets long queued messages scroll without changing delivery."""
        t = self.thread
        items = self.with_ran(t.items())
        if not self.expanded:
            return items
        queued = []
        for run in t.queued():
            m = t.messages.get(run['userMessageId'], {})
            if m.get('notification'):
                queued.append(dict(m['notification'], type='notification',
                                   id='queued:' + run['id']))
            elif from_agent(m):
                queued.append(dict(m, type='user_message', id='queued:' + run['id'],
                                   messageId=run['userMessageId'],
                                   queueSender=self.queued_sender(m),
                                   queueLabel='held' if run.get('queueHeld') else 'queued'))
        return items + queued if queued else items

    def scroll(self, n):
        if not self.thread or self.follow and n > 0:
            return
        items, limit = self.chat_items(), self.size[1] - self.inset
        if not items:
            return
        self.top, self.page_top, self.scrolled = self.page_top or self.top, None, True
        self.rewrap(items, limit)
        i, off = self.locate(items)
        off += n
        while off < 0 and i > 0:
            i -= 1
            off += len(self.lines(items, i, limit))
        while i < len(items) - 1 and off >= len(self.lines(items, i, limit)):
            off -= len(self.lines(items, i, limit))
            i += 1
        self.top, self.follow = (items[i]['id'], max(off, 0)), False

    # drawing

    def accent(self):
        return PEACH if self.thread.driver() == 'claudeAgent' else TEAL

    def name_colour(self):
        """Its session's, which no thread has before its first turn"""
        sid = self.thread.sid()
        if not sid or self.demo:
            return TEXT
        key = [sid, *pins()]
        if key != self.hue_asked:
            self.hue_asked = key

            def done(result):
                if not isinstance(result, Exception):
                    self.hues[sid], self.dirty = result, True
            self.do(lambda: identity_colour(sid), done)
        return self.hues.get(sid) or TEXT

    def hue(self, name):
        """Another agent's colour, '' until it is known or when nobody has that name"""
        if self.demo or '@' in name or ' ' in name:
            return ''
        if name not in self.their_hues:
            self.their_hues[name] = ''
            self.ask_hues([name])
        return self.their_hues[name]

    def ask_hues(self, names):
        """One at a time, so that a message to send never waits for all of them"""
        idle, self.to_ask = not self.to_ask, self.to_ask + names
        if not idle or not names:
            return

        def ask():
            name = self.to_ask[0]

            def done(result):
                self.to_ask.pop(0)
                if not isinstance(result, Exception) and result != self.their_hues[name]:
                    self.their_hues[name], self.cache, self.dirty = result, {}, True
                if self.to_ask:
                    ask()
            self.do(lambda: named_colour(name), done)
        ask()

    def follow_pins(self):
        now = pins()
        if self.pinned not in (None, now):
            self.ask_hues([n for n in self.their_hues if n not in self.to_ask])
        self.pinned = now

    def freeze(self):
        # WezTerm owns the selection
        self.frozen = self.screen.copy() or self.frame(*self.size)

    def identity_values(self):
        t = self.thread
        meta = t.thread if t.loaded else self.shell.threads.get(t.id) or t.thread
        project = self.shell.projects.get(meta.get('projectId'), {})
        driver = t.provider().get('driver')
        provider = 'claude' if driver == 'claudeAgent' else driver
        return (fold(clean(meta.get('title'))), provider, t.sid(),
                project.get('title'), meta.get('worktreePath') or project.get('workspaceRoot'))

    @staticmethod
    def model_words(selection):
        model = clean((selection or {}).get('model'))
        name = re.fullmatch(r'claude-([a-z]+)-(\d+)-(\d+)', model)
        if name:
            model = f'{name[1].title()} {name[2]}.{name[3]}'
        elif re.fullmatch(r'gpt-[\d.]+-[a-z]+', model):
            model = model.split('-')[-1].title()
        return ' '.join(filter(None, (model, clean(effort(selection)))))

    def identify(self):
        if self.starting:
            self.say('It has no id yet')
            return
        if self.identity is None:
            self.id_scroll = 0
        sid = self.thread.sid()
        self.identity = dict(sid=sid, status='Demo' if self.demo else 'Checking…')
        if self.demo or not sid:
            return
        panel = self.identity

        def done(pid):
            if self.identity is panel:
                panel['status'] = ('Unknown' if isinstance(pid, Exception) else
                                   f'Open in a terminal (PID {pid})' if pid else
                                   'No terminal detected')
        self.do(lambda: t3_safety.holder(sid), done)

    def identity_frame(self, h, w):
        name, provider, sid, project, folder = self.identity_values()
        if self.identity['sid'] != sid:
            self.identify()
        fields = [('Agent', '@' + name if name else None),
                  ('Message address', 't3:' + self.thread.id[-6:]),
                  ('T3 thread ID', self.thread.id),
                  ('Session ID', sid or 'no session yet'),
                  ('Project', project), ('Folder', folder)]
        if sid:
            fields.insert(3, ('Provider', provider))
            fields.append(('Terminal', self.identity['status']))
        rows, said = [], {'Agent': 'name', 'T3 thread ID': 't3 id',
                          'Session ID': f'{provider} id'}
        for label, value in fields:
            rows.append(f'{DIM}{label}{RESET}')
            whole = ' '.join(clean(value or 'Unknown').splitlines()).strip()
            known = value and label != 'Terminal' and (label != 'Session ID' or sid)
            # `t3:` and `@` say what it is. The agent's name is copied as it is typed after them
            copy = name if label == 'Agent' else whole
            rows.extend(self.copyable(said.get(label, label.lower()), copy, row) if known else row
                        for row in cut(whole, max(4, w)))
        room = max(h - 2, 1)
        self.id_scroll = max(0, min(self.id_scroll, len(rows) - room))
        self.show_rows('id', 1, rows, self.id_scroll, room)
        hint = self.copied_note() or 'Click to copy · esc back' + (
            ' · ↑ ↓ scroll' if len(rows) > room else '')
        return [BOLD + TEAL + 'Agent details' + RESET,
                *rows[self.id_scroll:self.id_scroll + room], DIM + hint + RESET]

    def header(self, w):
        t = self.thread
        colour, word = STATES[self.standing()] if t.loaded else (FAINT, 'loading')
        if self.archived() and word == 'idle':
            colour, word = FAINT, 'archived'
        if t.ended or self.link is not True:
            colour, word = RED, clean(t.ended or 'no link to T3')
        elif self.starting:
            failed = self.starting['state'] == 'failed'
            colour, word = (RED, 'not started') if failed else (YELLOW, 'starting')
        title, _, _, project, _ = self.identity_values()
        chosen = t.thread.get('modelSelection')
        used = t.provider().get('contextUsage') or {}
        percent = ''
        if used.get('usedTokens') is not None and used.get('maxTokens'):
            percent = f"{100 * used['usedTokens'] // used['maxTokens']}%"
        prefix = f' {FAINT}DEMO  {RESET}' if self.demo else ' '
        # Only a thread with no name is called by its id. /id has them all
        label = self.subagent_title() if self.subagent() else \
            '@' + title if title else 't3:' + clean(t.id[-6:])
        runtime = clean(t.thread.get('runtimeMode') or ACCESS)
        plan = f'{MAUVE}plan  ' if t.thread.get('interactionMode') == 'plan' else ''
        state = f'{plan}{colour}● {word}{RESET} '
        room = w - width(prefix + state) - 2
        whose, odd = self.accounts.words(
            t.provider().get('providerInstanceId') or (chosen or {}).get('instanceId'),
            self.folder(t.thread.get('projectId')))
        for account in (whose, re.split(',| till', whose)[0], ''):
            account = f' {account} ' if odd and account else account
            if width(account) + 2 + min(width(label), 13) <= room:
                break
        # The address, the account and the status before the rest
        label = fit(label, room - (width(account) + 2 if account else 0))
        room -= width(label) + (width(account) + 2 if account else 0)
        if whose and not account:
            room = 0
        extras = []
        for detail in (runtime if runtime != ACCESS else '', percent, self.model_words(chosen),
                       clean(project)):
            if detail and width(detail) + 2 > room:
                break
            if detail:
                extras.insert(0, (YELLOW if detail == runtime else DIM) + detail)
                room -= width(detail) + 2
        if percent and DIM + percent in extras and room >= 8:
            extras[extras.index(DIM + percent)] += ' context'
        label = self.copyable('name', title, label) if title else self.copyable('t3 id', t.id, label)
        left = f'{prefix}{BOLD}{self.name_colour()}{label}{RESET}'
        if account:
            left += f'  {ODD if odd else DIM}{account}{RESET}'
        right = ''.join(detail + RESET + '  ' for detail in extras) + state
        return clip(left + ' ' * max(1, w - width(left + right)) + right, w)

    def covers(self):
        """A question has the keyboard and nothing is in the box, so it stands in its place"""
        f = self.focus
        return bool(f and not self.editor.text and any(
            r['id'] == f['id'] for r, _ in self.thread.pending()))

    def question(self, w, room):
        ask = self.ask()
        if not ask:
            return []
        request, item, questions = ask
        more = len(self.thread.pending()) - 1
        extra = f' {FAINT}({more} more after it){RESET}' if more else ''
        if not questions:
            room = w - 3 - width(ANSI.sub('', extra))
            return [f'{PEACH}? {fit(self.elsewhere(request), room)}{RESET}{extra}']
        f = self.focus if self.focus and self.focus['id'] == request['id'] else None
        form = f or self.forms.get(request['id']) or {'index': 0, 'marked': set(), 'answers': {}}
        index, permission = form['index'], questions[0]['id'] is None
        q = questions[index] if index < len(questions) else None
        # Its text can still grow, when T3 has the whole command
        which = request['id'], q['question'] if q else None
        if self.asked != (which, index):
            self.asked, self.ask_top, self.ask_place = (which, index), 0, None
        head = [self.question_head(request, item, questions, form, w) + aside(extra)]
        if room < 9 and len(questions) == 1:
            head = []
        if q:
            words = tabs(clean(q['question'], raw=True).strip())
            if request['kind'] == 'file-change':
                words = '\n'.join(f'{GREEN if row[0] == "+" else RED}{row}{RESET}'
                                  if row[:1] in ('+', '-') and row[:4] not in ('+++ ', '--- ')
                                  else row for row in words.split('\n'))
            words = wrap(words, w - 4)
            words = [aside('  ') + f'{"" if permission else BOLD}{TEXT}{row}{RESET}'
                     for row in words]
        else:
            words = self.answers_given(questions, form, w)
        out, chosen, typing, size = self.question_choices(
            request, q, f, form, w, room - len(words) - 6)
        hint = '' if f else 'Send or clear your message to answer · ctrl-s puts it aside' \
            if self.editor.text else 'tab to answer' if not self.may_attend() \
            else 'You can answer in a moment'
        if f and f['sent']:
            hint = 'answering…'
        tail = [f'  {FAINT}{fit(hint, w - 2)}{RESET}'] if hint else []
        # Air where there is room for it, as Claude Code has it
        if room >= len(head + words + out + tail) + 4 + 3 * permission:
            line = f' {FAINT}{"╌" * (w - 2)}{RESET}'
            head = [f'{RULE}{"─" * w}{RESET}', *head, *([line] if permission else [''])]
            if permission:
                out, chosen = [line, '', f'  {TEXT}Do you want to allow it?{RESET}', *out], chosen + 3
            elif not q:
                out, chosen = ['', *out], chosen + 1
            tail = ['', *tail]
        # What is being asked can be read to its end, however long it is
        space = max(room - len(out) - len(head) - len(tail),
                    min(len(words), max(2, room // 2 - len(head))))
        words = self.part_of(words, space, w, which, permission)
        words = [*head, *words]
        out += tail
        space = max(room - len(words), 1)
        start = max(0, min(chosen - min(space // 2, max(space - size, 0)), len(out) - space))
        # Of a permission it says what is allowed, so never only its first lines
        self.choice_whole = not permission or chosen + size <= start + space
        self.choice_row = len(words) + chosen - start
        if typing is not None:
            self.typing = len(words) + chosen - start, typing
        return words + out[start:start + space]

    def question_head(self, request, item, questions, form, w):
        if questions[0]['id'] is None:
            what = APPROVAL_NAMES.get(request['kind'], 'Tool')
            if request['kind'] == 'mcp-elicitation':
                name = ' '.join(clean(item.get('appName') or '').split())
                what = 'Push hooks' if item.get('pushHooks') else \
                    f'MCP server {name}' if name else 'An MCP server'
            elif item.get('appName'):
                what += f' · {flow(clean(item["appName"]))} asks'  # a subagent, by its name
            return aside(f'  {BOLD}{PEACH}Permission{RESET}{FAINT} · {fit(what, w - 16)}{RESET}')
        names = [' '.join(clean(q.get('header') or '').split()) or f'Question {i}'
                 for i, q in enumerate(questions, 1)]
        if len(questions) == 1:
            return aside(f'  {BOLD}{PEACH}Question{RESET}{FAINT} · {fit(names[0], w - 14)}{RESET}'
                         if questions[0].get('header') else f'  {BOLD}{PEACH}Question{RESET}')
        out = []
        for i, name in enumerate([*names, 'Submit']):
            tick = ' ✓' if i < len(questions) and questions[i]['id'] in form['answers'] else ''
            look = f'{BOLD}\x1b[7m' if i == form['index'] else DIM
            out.append(f'{look} {name}{tick} {RESET}')
        row = f'  {BOLD}{PEACH}Questions{RESET} ' + ' '.join(out)
        if width(ANSI.sub('', row)) > w - 18:
            here = [*names, 'Submit'][form['index']]
            row = f'  {BOLD}{PEACH}Question {min(form["index"] + 1, len(questions))} of ' \
                f'{len(questions)}{RESET}{FAINT} · {fit(here, max(w - 34, 4))}{RESET}'
        return aside(row)

    def answers_given(self, questions, form, w):
        out = []
        for i, q in enumerate(questions, 1):
            name = ' '.join(clean(q.get('header') or q['question']).split())
            given = form['answers'].get(q['id'])
            given = ', '.join(given) if isinstance(given, list) else given
            given = ' '.join(clean(given).split()) if given else ''
            colour = TEXT if given else YELLOW
            rows = wrap(f'{fit(name, 24)}: {given or "no answer yet"}', w - 4)
            out += [aside('  ') + f'{colour}{row}{RESET}' for row in rows]
        return out

    def question_choices(self, request, q, f, form, w, room):
        """(rows, the row of the choice in front, the column of the cursor in words, how many
        rows that choice has)"""
        multi = bool(q and q.get('multiSelect'))
        options = [(o['label'], o.get('description') or '') for o in q['options']] if q else \
            [('Submit answers', ''), ('Stop the turn', '')]
        given = form['answers'].get(q['id']) if q and not multi else None
        values = [o.get('value') or o['label'] for o in q['options']] if q else []
        half = self.half.get((request['id'], form['index']), '')
        at = f['at'] if f else None
        # A line each for what the choices mean, if they all fit
        under = sum(1 + bool(about) for _, about in options) + 3 <= room
        out, chosen, typing, size = [], 0, None, 1

        def write(number):
            """The words being typed, after this"""
            nonlocal chosen, typing
            e = f['typing']
            rows = e.layout(max(w - 5 - len(number), 4))
            row = e.row(rows)
            for n, (a, b) in enumerate(rows):
                if n == row:
                    chosen = len(out)
                    typing = 4 + len(number) + width(drawn(e.text[a:e.at]))
                out.append((f'  {BLUE}❯ {number}' if not n else ' ' * (4 + len(number))) +
                           f'{TEXT}{drawn(e.text[a:b])}{RESET}')

        for i, (label, about) in enumerate(options):
            here = at == i
            if q and q.get('told') == i and (here and f['typing'] or half.strip()):
                number = f'{i + 1}. {label}, '
                if here and f['typing'].text:
                    write(number)
                    continue
                words = flow(clean(half, raw=True)) if half.strip() else TOLD
                if here:
                    chosen, typing = len(out), 4 + len(number)
                out.append(f'  {BLUE + "❯" if here else " "} {BLUE if here else TEXT}{number}{RESET}'
                           f'{TEXT if half.strip() else FAINT}'
                           f'{fit(words, max(w - 5 - len(number), 4))}{RESET}')
                continue
            if here:
                chosen = len(out)
            mark = ('[✓] ' if i in form['marked'] else '[ ] ') if multi else ''
            tick = ' ✓' if given is not None and values[i] == given else ''
            label = ' '.join(clean(label).split())
            rows = wrap(f'{i + 1}. {mark}{label}{tick}', w - 5)
            about = ' '.join(clean(about).split())
            if about == label:
                about = ''
            pad = ' ' * (3 + len(mark))
            if about and not under and len(rows) == 1 and width(rows[0] + about) + 7 <= w:
                rows[0] += f'{RESET}  {FAINT}{about}'
                about = ''
            out += [f'  {BLUE + "❯" if here and not n else " "} {BLUE if here else TEXT}'
                    f'{aside("   ") if n else ""}{row}{RESET}' for n, row in enumerate(rows)]
            if about:
                out += [aside(f'    {pad}') + FAINT + row + RESET
                        for row in wrap(about, max(w - 5 - len(pad), 4))]
            if here:
                size = len(out) - chosen
        if q and self.custom(q) is not None:
            i, here = len(options), at == len(options)
            mark = ('[✓] ' if half.strip() else '[ ] ') if multi else ''
            number = f'{i + 1}. {mark}'
            if here:
                chosen = len(out)
            if here and f['typing'] is not None and f['typing'].text:
                write(number)
            else:
                words = fit(flow(clean(half, raw=True)), max(w - 5 - len(number), 4)) \
                    if half.strip() else 'Type something else'
                tick = ' ✓' if given is not None and given not in values else ''
                out.append(f'  {BLUE + "❯" if here else " "} {BLUE if here else FAINT}{number}'
                           f'{RESET}{TEXT if half.strip() else FAINT}{words}{tick}{RESET}')
                if here:
                    typing = 4 + len(number)
        if multi:
            here = at == self.choice_count(q) - 1
            if here:
                chosen = len(out)
            word = 'Next' if len(self.ask()[2]) > 1 else 'Submit'
            out.append(f'  {BLUE + "❯" if here else " "} {BLUE if here else TEXT}   {word}{RESET}')
        return out, chosen, typing, size

    def question_hint(self):
        f, ask = self.focus, self.ask()
        if not ask or f['sent'] or ask[0]['id'] != f['id']:
            return ''
        q = self.asked_now()
        multi = q and q.get('multiSelect')
        does = 'enter to submit' if f['typing'] and not multi else 'type, then enter' if \
            f['typing'] else 'space to mark' if multi and f['at'] < len(q['options']) \
            else 'pgdn to read on, then enter' if f['at'] < len(q['options'] if q else ()) and \
            self.unread_choice(q, q['options'][f['at']].get('value'), self.once_shown()) \
            else 'enter to select'
        return ' · '.join(['↑↓ to move', *(['←→ to switch'] if len(ask[2]) > 1 else []), does,
                           'esc back' if self.editor.text else 'ctrl-g back' if self.subagent()
                           else 'esc to stop',
                           'tab to say why' if self.on_told(q) and not f['typing'] else
                           'tab for the message box'])

    def waiting_rows(self, w):
        """What no turn has read yet: as a sent message, in grey, and a line that says why"""
        t, blocks = self.thread, []

        def note(text, colour=FAINT):
            return f'{colour}{fit("  ⎿  " + text, w)}{RESET}'
        for run in t.queued():
            m = t.messages.get(run['userMessageId']) or {}
            word = 'held' if run.get('queueHeld') else 'queued'
            blocks.append(notice(m['notification'], w, queued=word) if m.get('notification') else
                          heard_lines(m, word, w, self.hue, self.queued_sender(m))
                          if from_agent(m) else self.queued_lines(m.get('text'), w))
        for m in self.sending:
            blocks.append(user_block(shortened(spelled(m['text'])), w, DIM, DIM) + [
                note('Not confirmed by T3 yet', YELLOW)] * (m['state'] == 'unconfirmed'))
        rows, most = [row for block in blocks for row in block], max(self.size[0] // 4, 4)
        if len(rows) > most:
            rows[most - 1:] = [f'  {FAINT}… {len(rows) - most + 1} more lines{RESET}']
        kept = not self.reads_now() or \
            any(q['userMessageId'] in self.left for q in self.for_now())
        mine = [m.get('text') or '' for run, m in self.queued_by_me()
                if kept or run['userMessageId'] not in self.eager]
        if any(r.get('queueHeld') for r in t.queued()):
            rows.append(note('Queue held · alt-q or a new message sends it', PEACH))
        elif mine and self.reads_now() and not all(map(is_command, mine)):
            rows.append(note('Queued · ctrl-enter to send now'))
        elif mine:
            rows.append(note('Queued' + ' · sent after this turn' * bool(t.active())))
        return rows

    def below(self, w):
        """Queued and unsent messages, then what is going on"""
        t = self.thread
        out, run = self.waiting_rows(w), t.active()
        out += self.background_rows(w) + self.subagent_row(w) + self.command_line(w)
        later = self.later_words()
        if later:
            out.append(f'{MAUVE}◌{RESET} {DIM}{fit(later, w - 3)}{RESET}')
        if run:
            spin = SPIN[int(time.time() * 4) % 4]
            for_ = spell(time.time() - epoch(run.get('startedAt') or run['requestedAt']))
            word = 'Stopping' if self.stopping else 'Waiting for you' if t.pending() else 'Working'
            hint = '' if self.stopping or self.subagent() or self.command_on() else \
                ' · esc to stop'
            out.append(f'{YELLOW}{spin}{RESET} {DIM}{word} {for_}{FAINT}{hint}{RESET}')
        elif not out:
            out += self.worked(w)
            last = max((cp for cp in t.checkpoints.values()
                        if cp.get('status') == 'ready' and cp.get('appRunOrdinal')),
                       key=lambda cp: cp['appRunOrdinal'], default=None)
            files = last.get('files') if last and t.may_have_written(
                last['appRunOrdinal']) else None
            if files:
                plus = sum(f.get('additions') or 0 for f in files)
                minus = sum(f.get('deletions') or 0 for f in files)
                # T3 compares the whole folder, where others may be at work too
                text = f' {DIM}Folder changed during turn {last["appRunOrdinal"]}'
                for more in (f'  {GREEN}+{plus} {RED}-{minus}', f'   {DIM}ctrl-t review'):
                    count = f' · {len(files)} file{"s" if len(files) != 1 else ""}'
                    if 'file' not in text and width(text + count + more) <= w:
                        text += count
                    if width(text + more) <= w:
                        text += more
                out.append(text + RESET)
        return out + self.along_line(w)

    def worked(self, w):
        """How long the last turn took and when it ended, where Working was"""
        run = max((r for r in self.thread.runs.values() if r['status'] in DONE and
                   r['status'] != 'rolled_back' and r.get('startedAt')),
                  key=lambda r: r['ordinal'], default={})
        a, b = epoch(run.get('startedAt')), epoch(run.get('completedAt'))
        if not a or not b:
            return []
        word = {'completed': 'Worked', 'failed': 'Failed after'}.get(run['status'], 'Stopped after')
        return [f'{FAINT}{fit(f"  {word} {spell(b - a)} · {when(b)}", w)}{RESET}']

    def background_rows(self, w):
        """What the agent has running in the background, during its turn and after"""
        said = [' '.join(clean(j.get('description') or j.get('command') or 'a job').split())
                for j in self.thread.provider().get('pendingBackgroundTasks') or []
                if j.get('childThreadId') not in self.shell.threads
                # About to end, a subagent is in it without its thread
                and not self.thread.native_subagent(j.get('taskId'))]
        if not said:
            return []
        if self.expanded and len(said) > 1:
            return [f'{MAUVE}◌{RESET} {DIM}{trim("In the background: " + s, w - 2)}{RESET}'
                    for s in said[:6]]
        head = 'In the background' if len(said) == 1 else f'{len(said)} in the background'
        return [f'{MAUVE}◌{RESET} {DIM}{trim(head + ": " + " · ".join(said), w - 2)}{RESET}']

    def composer(self, h, w):
        return self.box(self.editor, h, w, FAINT if self.focus else TEAL if self.in_shell() else
                        self.accent(),
                        'Press up to edit queued messages'
                        if self.to_edit() and not self.cleared_last() else
                        f'Only to read, and to answer what it asks · ctrl-g back to '
                        f'{self.works_for()[1]}' if self.subagent() else
                        self.only_read() if self.archived() else self.suggested() or
                        'Message' if not self.thread.active() else 'Message, read in this turn'
                        if self.reads_now() else 'Message, queued after this turn')

    def box(self, editor, h, w, colour, hint):
        rows = editor.layout(w - 4)
        at = editor.row(rows)
        most = max(min(len(rows), h // 3), 1)
        # It moves no more than the cursor needs, or a click would pull its line away
        start = editor.top = max(0, min(max(editor.top, at - most + 1), at, len(rows) - most))
        box = []
        for i, (a, b) in enumerate(rows[start:start + most]):
            lead = f'{colour}❯{RESET} ' if i + start == 0 else '  '
            join = JOIN % 0 if a and editor.raw[a - 1] != '\n' else ''
            box.append(join + aside(lead) + editor.shown(a, b))
        if not editor.text:
            box[0] += FAINT + fit(hint, w - 3) + RESET
        x = 2 + editor.wide(rows[at][0], editor.at)
        self.boxed = box, editor, rows, start
        return box, (at - start, x)

    def conversation(self, h, w):
        self.cursor = self.typing = None
        self.listing = False
        if self.help:
            return self.help_frame(h, w, HELP)
        if self.picker:
            return self.picker_frame(h, w)
        t = self.thread
        if not t and self.panel:
            box, cursor = self.panel_box(h, w)
            rows = self.panel_offers(self.panel_rows(w, h), w, h, len(box))
            rows = [''] * max(0, h - 3 - len(box) - len(rows)) + rows
            self.cursor = len(rows) + 1 + cursor[0], cursor[1]
            self.box_y = len(rows) + 1
            line = f'{RULE}{"─" * w}{RESET}'
            return [*rows, line, *box, line, self.footer(w)]
        if not t:
            return [f' {FAINT}{"Looking for the thread…" if self.link is True else self.link}{RESET}']
        box, cursor = self.composer(h, w)
        self.box_height = len(box)
        low, self.ask_page = self.below(w), 0
        covers = self.covers()
        if covers:
            box = []
        question = panel = self.question(
            w, max(h - (5 if covers else 7) - len(box) - len(low), 4))
        if self.addressing is not None:
            panel, low = self.addresses(w, h), []
            box = [f' {MAUVE}@{RESET} ' + flat(self.addressing.text)]
            cursor = (0, 3 + width(flat(self.addressing.text[:self.addressing.at])))
        elif self.search:
            panel, low = self.search_rows(w, h), []
            box, cursor = self.search_box(w)
        elif self.seek and self.seek['bar']:
            panel, covers = [], False
            box, cursor = self.seek_box(w)
        elif self.panel:
            box, cursor = self.panel_box(h, w)
            panel, low = self.panel_offers(self.panel_rows(w, h), w, h, len(box)), []
        elif self.rewind:
            panel, self.listing = self.back_rows(w, h), True
        elif self.usage:
            panel, self.listing = self.usage_panel(w, h), True
        elif self.recipient:
            low = [self.to_line(w)]
        elif self.offering():
            panel, self.listing = self.offer_rows(w, h), True
        frame = 2 if covers else 4
        history = h - frame - len(box) - len(panel) - len(low)
        if history < 3:
            room = max(1, h - frame - len(box) - len(panel) - 3)
            low = low[:room - 1] + low[-1:] if len(low) > room else low
            history = h - frame - len(box) - len(panel) - len(low)
        if history < 1:
            panel, history = panel[:1], max(h - frame - len(box) - len(panel[:1]) - len(low), 0)
        if panel is not question:
            self.part, self.ask_page = None, 0
        # What is still open is in the panel below, once
        asked = {r['id'] for r, _ in t.pending()}
        items = self.chat_items()
        if asked:
            items = [i for i in items if i.get('requestId') not in asked]
        if not t.loaded:
            # Do not move a saved scroll anchor before the first snapshot.
            row = self.shell.threads.get(t.id) or self.archive.threads.get(t.id) or t.thread
            title = clean(row.get('title') or t.id)
            shown = [f' {DIM}Opening {fit(title, w - 10)}…{RESET}']
            if history > 1:
                shown += [FAINT + ANSI.sub('', row) + RESET
                          for row in self.loading[-(history-1):]]
        else:
            if self.sel and self.sel['dragging'] and self.sel['view'].startswith('chat'):
                self.follow = False
            shown = self.window(items, history, w)
            self.shown_items = items
            self.body = dict(view='chat ' + t.id, y=1, x=self.inset, height=history,
                             rows=self.rows_shown(items, history, w))
        if t.loaded and not items:
            word = 'Type the first message' if self.starting else 'No messages yet'
            shown = [f' {FAINT}{word}{RESET}']
        shown = shown + [''] * (history - len(shown))
        if not self.follow and not self.page_top and t.loaded:
            word = f' {self.unseen} new below, end to follow ' if self.unseen else \
                ' scrolled back, end to follow '
            rule = f'{RULE}──{RESET}{YELLOW if self.unseen else FAINT}{word}{RESET}{RULE}'
            rule = rule + '─' * max(w - 2 - len(word), 0) + RESET
        else:
            rule = f'{RULE}{"─" * w}{RESET}'
        above = 1 + len(shown)
        if covers:
            above += len(low)
            out = [self.header(w), *shown, *low, *panel, self.footer(w)]
        else:
            # A list belongs right above the box, what waits stays in sight over it
            under = [*low, *panel] if self.listing else [*panel, *low]
            out = [self.header(w), *shown, *under, rule, *box, f'{RULE}{"─" * w}{RESET}',
                   self.footer(w)]
        if self.focus and self.choice_row < len(panel):
            self.choice_y = above + self.choice_row
        if self.typing:
            self.cursor = above + self.typing[0], self.typing[1]
        elif not self.focus or self.seek:
            self.cursor = (2 + len(shown) + len(panel) + len(low) + cursor[0],
                           cursor[1])
        if self.seek and not self.seek['bar']:
            self.cursor = None  # letters do not go to the box now
        self.box_y = 2 + len(shown) + len(panel) + len(low)
        if not self.boxed or box is not self.boxed[0]:
            self.boxed = None
        return out

    def footer(self, w):
        p, e = self.panel, self.editor if self.thread and self.addressing is None else None
        if p:
            e = p['text'] if p['kind'] == 'new' and not p['field'] else None
        if e and e.status and not self.focus:
            # Always, whatever else it says: the same letter types or deletes
            return f' {BOLD}{e.status}{RESET}{self.named_note(max(w - width(e.status) - 1, 4))}'
        return self.named_note(w)

    def named_note(self, w):
        """The title as it is written, what the agent said last, then the note. Only the key hints
        are cut for them, any other note is whole"""
        said, t = self.footnote(w), self.thread
        if not t or w < 40 or self.panel or self.seek or self.search or \
                self.addressing is not None:
            return said
        meta = t.thread if t.loaded else self.shell.threads.get(t.id) or t.thread
        title = fit(' '.join(clean(meta.get('title')).split()), min(w // 2, 48))
        note = ANSI.sub('', self.footnote(999)).strip()
        hints = self.key_hints()
        room, few = w - width(title) - 2, 24
        need = width(note) + 2
        if note == ' · '.join(hints):
            # As many of them as leave it a few words
            sizes = [width(' · '.join(hints[:n])) + 3 for n in (2, 1)] + [few + 3]
            need = next((n for n in sizes if room - n >= few + 3), min(sizes))
        if not title or need > room:
            return said
        latest = fit(self.latest(), room - need - 3) if room - need >= few + 3 else ''
        room -= width(latest) + 3 if latest else 0
        latest = f'{FAINT} · {RESET}{DIM}{latest}{RESET}' if latest else ''
        return f' {TEXT}{title}{RESET}{latest} {self.footnote(room)}'

    def latest(self):
        """No model is asked: the agent's own last words are the summary"""
        text = next((i['text'] for i in reversed(self.thread.items())
                     if i['type'] == 'assistant_message' and (i.get('text') or '').strip()), '')
        if text != self.last_words[0]:
            self.last_words = text, opening(text)
        return self.last_words[1]

    def key_hints(self):
        return ['enter sends · tab queues · ctrl-enter cuts in' if self.reads_now() else
                'enter queues' if self.thread.active() else
                'tab takes the suggestion' if self.suggested() else 'enter sends',
                'ctrl-p threads', '@ message · /id · ? shortcuts']

    def footnote(self, w):
        if self.copied_note():
            return f' {GREEN}{fit(self.copied_note(), w - 2)}{RESET}'
        if self.posting:
            return f' {MAUVE}Sending message…{RESET}'
        if self.addressing is not None:
            return f' {DIM}@@ for a literal @ · paste to insert text{RESET}'
        if self.search:
            return ''
        if self.seek and not self.panel:
            return self.seek_words(w)
        if self.offering():
            return f' {DIM}{fit(self.offer_words(), w - 2)}{RESET}'
        if self.moving and self.moving[0][-1] == self.editor.text:
            return f' {YELLOW}{fit(self.moving[1], w - 2)}{RESET}'
        if self.notice and time.time() < self.notice_until:
            return f' {YELLOW}{fit(clean(self.notice), w - 2)}{RESET}'
        if self.link is not True:
            return f' {RED}{fit(f"{clean(self.link)}, trying again", w - 2)}{RESET}'
        if self.going and self.thread and self.going_in == self.thread.id:
            return f' {MAUVE}{self.going}{RESET}'
        if self.focus and self.question_hint():
            return f'  {DIM}{fit(self.question_hint(), w - 3)}{RESET}'
        if self.panel:
            return ''
        if self.starting and self.starting['state'] == 'failed':
            again = 'enter starts it on ' + (self.accounts.of(
                self.starting['launch']['selection']['instanceId']) or 'another') \
                if self.starting.get('anyway') else 'enter tries again'
            text = f"Not started: {self.named(self.starting['error'])} · {again} · " \
                'tab changes it · esc back'
            return f' {RED}{fit(clean(text), w - 2)}{RESET}'
        t = self.thread
        if not self.recipient and not self.focus and self.cold and self.cold == self.editor.text:
            return f' {YELLOW}{fit(self.asks_first(), w - 2)}{RESET}'
        if self.recipient and self.recipient.get('told'):
            text = 'The first version was sent · enter sends this one too · esc back'
            return f' {YELLOW}{fit(text, w - 2)}{RESET}'
        if self.in_shell():
            return self.shell_words(w)
        if self.sending:
            text = ('Sent as soon as the thread is there' if self.starting else
                    'Waiting for T3 to confirm delivery'
                    if any(m['state'] == 'unconfirmed' for m in self.sending)
                    else 'Sending to T3…')
            return f' {DIM}{fit(text, w - 2)}{RESET}'
        count = sum(m.get('state') == 'unread' for m in self.inbox)
        if count:
            return f' {MAUVE}{count} unread · ctrl-n messages{RESET}'
        if self.mail_result and not self.editor.text:
            r = self.mail_result
            text = f"To {self.called(r['to'])} · {clean(r['state'])} · ctrl-n messages"
            return f' {DIM}{fit(text, w - 2)}{RESET}'
        if self.from_history():
            return f' {DIM}{fit("earlier message · esc or down goes back", w - 2)}{RESET}'
        if self.from_queue():
            text = 'taken out of the queue · enter sends it' + \
                ' · tab queues it again' * bool(self.reads_now() and t.active())
            return f' {DIM}{fit(text, w - 2)}{RESET}'
        if self.stash:
            text = 'text put aside · ctrl-s ' + ('swaps it in' if self.editor.text else
                                                 'brings it back')
            return f' {DIM}{fit(text, w - 2)}{RESET}'
        if self.subagent():
            words = 'ctrl-g back · ' + 'esc twice stops it · ' * self.can_stop() + \
                'ctrl-p threads · /id · ? shortcuts'
            return f' {DIM}{fit(words, w - 2)}{RESET}'
        if self.recipient:
            return f' {DIM}{fit("enter sends it to the agent · esc back to this thread", w - 2)}{RESET}'
        if t and t.ended:
            return f' {DIM}{fit("ctrl-p threads · /id · ? shortcuts", w - 2)}{RESET}'
        if self.editor.after_paste():
            text = 'paste again or click it to open it · enter sends all of it'
            return f' {DIM}{fit(text, w - 2)}{RESET}'
        return f' {DIM}{fit(" · ".join(self.key_hints()), w - 2)}{RESET}'

    def thread_row(self, t, size, selected, detailed=False):
        here = self.thread and self.thread.id == t['id']
        colour, word = STATES[self.standing() if here and self.thread.loaded else
                              self.shell.state(t)]
        icon = {'working': '◉', 'asking': '?', 'errored': '!', 'idle': '○',
                'parked': '◌'}[word]
        if here and word == 'idle':
            icon = '●'
        when = age(epoch(t.get('updatedAt')))
        detail = ''
        if detailed:
            project = fit(clean(self.shell.project(t)), 15)
            detail = f'  {DIM}{project}  {colour}{word:<7}'
            account = self.accounts.of((t.get('modelSelection') or {}).get('instanceId'))
            if account and size >= 70:
                detail = f'  {DIM}{account}{detail}'
        if size - width(detail) >= 36:
            detail = f"  {BLUE}{self.copyable('t3 id', t['id'], 't3:' + tail(t['id']))}" + detail
        side = f'{detail} {FAINT}{when:>4} '
        mark = '▎' if selected else ' '
        title = '└ ' * is_subagent(t) + clean(t.get('title'))
        title = fit(title, size - 5 - width(side))
        row = (f'{USER_BG if selected else ""}{self.accent() if self.thread else BLUE}'
               f'{mark} {colour}{icon} {BOLD + TEXT if selected else DIM}{title}')
        return row + ' ' * max(0, size - width(row + side)) + side + RESET

    def rail(self, h, w):
        rows, top = self.shell.rows(), self.shell.top(self.thread.id)
        # Keep the active thread in view
        active = next((i for i, t in enumerate(rows) if t['id'] == top), 0)
        room = h - 5
        start = min(max(0, active - room // 2), max(0, len(rows) - room))
        lines = [f' {BOLD}{TEXT}Threads{RESET}  {DIM}{len(rows)}{RESET}', '']
        for row in rows[start:start + room]:
            lines.append(self.thread_row(row, w, row['id'] == top))
        lines.extend([''] * (h - len(lines) - 3))
        lines += [f'{RULE}{"─" * w}{RESET}', f' {DIM}^P  Find thread{RESET}',
                  f' {DIM}^G  Previous   ^X  Hide{RESET}']
        return lines

    def frame(self, h, w):
        self.links, self.body, self.part = [], None, None
        self.boxed, self.box_y = None, None
        self.inset = 0
        if self.identity is not None and self.frozen is None:
            self.cursor = None
            return self.identity_frame(h, w)
        if self.frozen is not None:
            self.cursor = None
            rows = self.frozen[:max(0, h-1)]
            return rows + [TEAL + ' Frozen · drag to copy · esc to go live' + RESET]
        if self.show_mail:
            self.cursor = None
            return self.inbox_frame(h, w)
        if self.review:
            self.cursor = None
            rows, review = self.review.render(h, w), self.review
            if review.files:
                self.show_rows('diff', 3, review.rows, review.top, review.page, review.side)
            return rows
        if self.picker:
            return self.picker_frame(h, w)
        if (self.thread and self.sidebar and not self.help and h >= 18 and
                w >= 112 and len(self.shell.threads) > 1):
            self.inset = min(34, w // 4)
        rows = self.conversation(h, w - self.inset)
        if not self.inset:
            return rows
        left = self.rail(h, self.inset - 1)
        self.prefix = []
        for row in left:
            label = clip(row.replace('\n', ' '), self.inset - 1)
            gap = ' ' * max(0, self.inset - 1 - width(label))
            self.prefix.append(f'{label}{RESET}{gap}{RULE}│{RESET}')
        if self.cursor:
            self.cursor = self.cursor[0], self.cursor[1] + self.inset
        return [a + b for a, b in zip(self.prefix, rows)]

    def picker_frame(self, h, w):
        # Borrow the last screen, without moving its scroll position or draft.
        rows = self.picks()
        self.keep_mark(rows)
        full = w < 62 or h < 12
        size = w if full else min(84, w - 8)
        room = max(1, min(13, h - 8))
        start = max(0, min(self.picked - room // 2, len(rows) - room))
        title = 'Switch thread' if self.thread else 'T3 threads'
        head = f' {BOLD}{TEXT}{title}  {DIM}{sum(bool(t) and not t.get("far") for t in rows)}{RESET}'
        out = [head + self.far_note(size - width(head)),
               f' {BLUE}/{RESET} {self.filter.text}', f'{RULE}{"─" * size}{RESET}']
        for i, t in enumerate(rows[start:start + room], start):
            if not t:
                mark = f'{USER_BG}{BLUE}▎' if i == self.picked else ' '
                out.append(f'{mark} {BLUE}+ New thread' + ' ' * max(0, size - 14) + RESET)
                continue
            draw_row = self.far_row if t.get('far') else self.found_row \
                if t.get('archivedAt') or t.get('quote') else self.thread_row
            out.append(draw_row(t, size, i == self.picked, size >= 55))
        if not any(rows):
            word = self.link if self.link is not True else 'Loading…' if not self.shell.loaded \
                else 'Looking in what was said…' if self.looking() else \
                NO_ANSWER if self.no_answer else \
                'No thread matches' if self.filter.text else 'T3 has no threads yet'
            out.append(f'   {FAINT}{fit(clean(word), size - 4)}{RESET}')
        note = self.copied_note() or (
            self.notice if self.notice and time.time() < self.notice_until else
            NO_ANSWER if self.no_answer and any(rows) else '')
        out += ['', f' {YELLOW}{clean(note)}{RESET}' if note else
                f' {DIM}type to filter · enter opens · esc '
                f'{"back" if self.thread else "quits"}{RESET}']
        x = 3 + width(self.filter.text[:self.filter.at])
        if full:
            self.cursor = 1, x
            return out
        base = list(self.backdrop[:h]) if self.thread else []
        base += [''] * (h - len(base))
        top, left = max(1, (h - len(out)) // 3), (w - size) // 2
        self.cursor = top + 1, min(left + x, left + size - 1)
        base[top - 1] = ' ' * left + BLUE + '╭' + '─' * size + '╮' + RESET
        for i, row in enumerate(out):
            line = clip(row.replace('\n', ' '), size)
            gap = ' ' * max(0, size - width(line))
            base[top + i] = f'{" " * left}{BLUE}│{RESET}{line}{RESET}{gap}{BLUE}│{RESET}'
        base[top + len(out)] = ' ' * left + BLUE + '╰' + '─' * size + '╯' + RESET
        return base

    def echo(self):
        """Update the draft over the last frame, leaving pending stream work queued."""
        h, w = self.size
        if (self.identity is not None or self.frozen is not None or
                self.picker or self.help or self.focus or self.addressing is not None or
                self.thread and self.thread.pending()
                or self.panel or self.search or self.seek or self.listing or self.offering()
                or self.show_mail or self.review or self.posting or not self.thread or
                not self.screen or h < 8 or not getattr(self, 'box_height', 0)):
            return False
        w -= self.inset
        box, cursor = self.composer(h, w)
        if self.box_height != len(box):
            return False
        lines = self.screen.copy()
        top = h - 2 - len(box)
        lines[top:h - 2] = [clip(row, w) for row in box]
        lines[-1] = clip(self.footer(w).replace('\n', ' '), w)
        for y in (*range(top, h - 2), h - 1):
            self.raw[y] = self.prefix[y] + lines[y] if self.inset else lines[y]
            lines[y] = self.linked(y, self.raw[y])
        self.cursor = (top + cursor[0], cursor[1] + self.inset)
        self.write(lines)
        return True

    def paint(self, force=False):
        self.box_height = 0
        h, w = os.get_terminal_size(sys.stdout.fileno())[::-1]
        if (h, w) != self.size:
            self.size, self.screen = (h, w), []
            # The rows it was made of are gone
            self.unselect()
        rows = [clip(row.replace('\n', ' '), w) for row in self.frame(h, w)[:h]]
        rows += [''] * (h - len(rows))
        self.hits = {}
        lines = [self.linked(y, row) for y, row in enumerate(self.highlight(self.lit(rows)))]
        self.write(lines)
        self.was_drawn()

    def write(self, lines):
        h, w = self.size
        out = ['\x1b[?2026h\x1b[?25l']
        capture = self.frozen is None
        if self.mouse != capture:
            out.append(CAPTURE if capture else RELEASE)
            self.mouse = capture
        if not self.screen:
            out.append('\x1b[0m\x1b[2J')
            self.screen = [None] * h
        for i, line in enumerate(lines):
            if line != self.screen[i]:
                # Erased first: after a full row the cursor is still on its last cell
                out.append(f'\x1b[{i + 1};1H\x1b[0m\x1b[K{linking(line)}\x1b[0m')
        self.screen = lines
        if self.cursor and self.cursor[0] < h:
            out.append(f'\x1b[{self.cursor[0] + 1};{min(self.cursor[1], w - 1) + 1}H\x1b[?25h')
        row = self.its_top() or self.thread and self.thread.thread
        title = ' '.join(clean(row.get('title')).split()) if row else 'T3 threads'
        if not self.demo and title != getattr(self, 'title', None):
            self.title = title
            out.append(f'\x1b]2;{title}\x1b\\')
        out.append('\x1b[?2026l')
        data = ''.join(out).encode('utf-8', 'replace')
        while data:
            data = data[os.write(sys.stdout.fileno(), data):]

    # the loop

    def loop(self):
        fd = sys.stdin.fileno()
        self.client.subscribe('shell', 'orchestration.subscribeShell', {})
        for jobs in (self.jobs, self.mail_jobs, self.list_jobs):
            threading.Thread(target=self.work, args=(jobs,), daemon=True).start()
        painted, saved, escape = 0, time.monotonic(), 0
        while self.running:
            now = time.monotonic()
            self.poll_mail(now)
            self.look(now)
            self.mind_far(now)
            self.mind_back(now)
            self.mind_usage(now)
            self.mind_seek()
            self.mind_commands(now)
            self.mind_outside(fd)
            self.mind_dial()
            self.changed()
            self.update(now)
            if self.restarting:
                break  # the rest is for the new one: half a paste or a message would be lost
            if self.pane_link:
                self.show_pane()
            self.attend(now, bool(select.select([fd], [], [], 0)[0] or self.keys.buffer))
            busy = self.thread and self.thread.active() and not self.picker
            tick = int(now * 4) if busy else (
                self.notice_until < time.time(), self.copied[1] < time.time(),
                bool(self.thread and self.at_work()) and int(now))
            if tick != getattr(self, 'tick', None):
                self.tick, self.dirty = tick, True
            if self.pull(now):
                self.dirty, painted = True, 0
            # Coalesce server updates. Local edits bypass this deadline.
            if self.dirty and not self.outside and now - painted >= 0.033:
                self.dirty = False
                self.paint()
                painted = now
            if now - saved > 0.5:
                self.take_drafts()
                self.take_left()
                self.save(background=True)
                self.save_words(background=True)
                if self.thread:
                    self.name_colour()
                    self.follow_pins()
                saved = now
            wait = 0.04 if self.keys.buffer else 0.05 if self.asked_at[0] and self.may_attend() \
                else 0.25
            if self.dirty and not self.outside:
                wait = min(wait, max(0, painted + 0.033 - time.monotonic()))
            if self.pulling() or self.looking() or self.open_at or self.outside or self.edit_asked:
                wait = min(wait, 0.05)
            if not self.events.empty():
                wait = 0
            try:
                ready = select.select([self.wake_r] if self.outside else [fd, self.wake_r],
                                      [], [], wait)[0]
            except InterruptedError:
                continue
            if fd in ready:
                data = os.read(fd, 65536)
                if not data:
                    return
                escape = time.time()
                pending = self.dirty
                edits = not (self.sel or self.help or self.picker or self.focus or
                             self.frozen is not None or self.identity is not None)
                for kind, value in self.keys.feed(data):
                    edits &= kind in ('text', 'paste') or (kind == 'key' and
                             value in ('left', 'right', 'backspace', 'delete', 'c-w', 'c-u'))
                    self.key(kind, value)
                if edits and self.echo():
                    self.dirty = pending
                else:
                    painted = 0
            elif self.keys.buffer and not self.outside and time.time() - escape > 0.03:
                painted = 0
                for kind, value in self.keys.flush():
                    self.key(kind, value)
            if self.wake_r in ready:
                os.read(self.wake_r, 65536)
            # A burst of tool events must still give the keyboard a turn.
            for _ in range(128):
                try:
                    event = self.events.get_nowait()
                except queue.Empty:
                    break
                if event[0] == 't3':
                    self.on_t3(event[1], event[2])
                else:
                    event[1](event[2])
                    self.dirty = True


def between(mode, on):
    """The terminal while one version follows the other: what is typed is not echoed over the
    picture, an enter stays one, and ctrl-c and ctrl-s are keys. `on` False is the way back"""
    mode = list(mode)
    for at, bits in ((0, termios.ICRNL | termios.IXON),
                     (3, termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)):
        mode[at] = mode[at] & ~bits if on else mode[at] | bits
    mode[3] &= ~termios.NOFLSH
    return mode


def waits():
    """No T3 yet, for as long as it takes: ctrl-c leaves again"""
    if os.environ.get(SAID):
        mode = termios.tcgetattr(sys.stdin.fileno())
        mode[3] |= termios.ISIG | termios.NOFLSH  # with it, what was typed stays for `give_back`
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSANOW, mode)


# What a terminal answers to a program that was here before, up to its end, and the old way to
# tell of the mouse. Not in a paste
ANSWER = re.compile(rb'(\x1b\[200~.*?(?:\x1b\[201~|\Z))|'
                    rb'\x1b(?:\][^\x07\x1b]*|[PX^_][^\x1b]*)(?:\x07|\x1b\\)|\x1b\[M.{3}', re.S)


def ahead(app, fd):
    """What was typed before there was anything to see: its words are for the box. Nothing in it
    may answer, send, stop or close, so an enter is a new line and other keys are dropped"""
    data, end = b'', time.monotonic() + .5
    # The rest of a key or of an answer may be on its way
    while time.monotonic() < end and select.select([fd], [], [], .03 * (b'\x1b' in data))[0]:
        if not (more := os.read(fd, 65536)):
            break
        data += more
    rows = app.keys.feed(ANSWER.sub(lambda m: m[1] or b'', data))
    app.keys.flush()  # an esc
    app.first_keys = []
    for kind, value in rows:
        if kind == 'key' and value.endswith('enter'):
            value = 'c-j'
        elif kind == 'key' and re.fullmatch('m-[^\\W_]', value):
            kind, value = 'text', value[2:]  # an esc and then a word, read at once
        if kind in ('text', 'paste') or value in ('c-j', 'backspace', 'c-w', 'c-u'):
            app.first_keys.append((kind, value))
    app.blind = bool(app.first_keys)


def run(app, typed=False):
    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    if app.new_here:
        before = between(before, False)
    app.terminal = before
    failed = None

    def stop(*_):
        app.running = False

    def resized(*_):
        app.dirty = True
        try:
            os.write(app.wake_w, b'.')
        except OSError:
            pass
    for name in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(name, stop)
    signal.signal(signal.SIGWINCH, resized)
    try:
        # What was typed since the command is the start of a message
        tty.setraw(fd, termios.TCSADRAIN)
        os.write(sys.stdout.fileno(), ENTER.encode())
        if not typed:
            ahead(app, fd)
        app.loop()
    except OSError:
        pass  # the terminal went away
    except Exception:
        failed = traceback.format_exc()
    finally:
        try:
            app.end_outside()
            app.end_commands()
            if app.thread:
                app.closed_words(True)
            app.save()
            app.save_words()
            app.finish()
        finally:
            try:
                # The last picture stays while the new version starts
                if not app.restarting:
                    os.write(sys.stdout.fileno(), LEAVE.encode())
                termios.tcsetattr(fd, termios.TCSADRAIN,
                                  between(before, True) if app.restarting else before)
            except (OSError, termios.error):
                pass
    return failed


def give_back():
    """The terminal, when no new version follows after all. A shell below would run what was
    typed for the agent: it is shown instead"""
    fd, data = sys.stdin.fileno(), b''
    while select.select([fd], [], [], 0)[0] and (more := os.read(fd, 65536)):
        data += more
    os.write(sys.stdout.fileno(), LEAVE.encode())
    termios.tcsetattr(fd, termios.TCSAFLUSH, between(termios.tcgetattr(fd), False))
    words = ''.join('\n' if value == 'enter' else value if kind in ('text', 'paste') else ''
                    for kind, value in Keys().feed(data + PASTED)).strip()
    if words:
        print(f'cc-t3-ui: typed and not sent:\n{words}', file=sys.stderr)


def main():
    p = argparse.ArgumentParser(prog='cc-t3-ui', description=__doc__)
    p.add_argument('thread', nargs='?', help='a thread id or its title; none: choose one')
    p.add_argument('--demo', action='store_true', help='offline sample conversations')
    p.add_argument('--pick', action='store_true', help='choose a thread without changing the last one')
    p.add_argument('--new', choices=('claude', 'codex'),
                   help='a new thread for this folder; THREAD is then its first message')
    for word in ('account', 'model', 'effort'):
        p.add_argument('--' + word, default='', help='of a --new one')
    p.add_argument('--check', action='store_true', help='whether this version starts at all')
    p.add_argument('--base', help="T3's data directory (T3CODE_HOME, ~/.t3)")
    args = p.parse_args()
    if args.check:
        return check()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit('cc-t3-ui: needs a terminal')
    if args.demo:
        import t3_demo
        return t3_demo.run_demo(sys.modules[__name__], args.thread)
    client = Client(args.base)
    app = App(client, None if args.new else args.thread, mail=True)
    root = cache_folder()
    tag = hashlib.sha256(client.base.encode()).hexdigest()[:20]
    app.remember = root/f'last-{tag}'
    if args.pick:
        app.remember = None
    link = app.pane_link = Pane(client, app.shell, None if args.new else args.thread)
    try:
        # Something else can be started instead of a new one, so no waiting for T3
        client.start() if args.new else link.connect(waits)
        if args.new:
            import t3_new
            if why := t3_new.prepare(app, args):
                link.close()
                client.close()
                print(f'native, not T3: {why}', file=sys.stderr)
                sys.exit(t3_new.NATIVE)
    except (T3Error, KeyboardInterrupt) as error:
        link.close()
        if os.environ.get(SAID):
            give_back()
        if args.new and str(error):
            print(f'native, not T3: {error}', file=sys.stderr)
            sys.exit(3)
        sys.exit(f'cc-t3-ui: {error}' if str(error) else 130)
    if client.version not in VERIFIED:
        app.say(f'T3 is {client.version}, this was checked with {VERIFIED[-1]}', 6)
    app.previous = os.environ.pop(BEFORE, None)
    updated = app.new_here = bool(os.environ.pop(SAID, ''))
    failed = run(app, bool(args.new) or updated)
    if app.restarting and not failed:
        # Its record stays: the same process shows the same thread in a moment
        client.close()
        try:
            app.replace(args.base)
        except OSError as error:
            give_back()
            failed = f'cc-t3-ui: could not restart: {error}'
    link.close()
    # What was already on its way gets a moment, else it is found again next time
    wait_until(lambda: not app.sending or not client.link_up.is_set(), 0.5)
    if not client.close():
        print('cc-t3-ui: could not revoke its T3 session, it expires in 12h', file=sys.stderr)
    if failed:
        print(failed, file=sys.stderr)
        sys.exit(1)
    for kept in app.later.values():
        for name, value in kept.items():
            print(f'Not changed, the turn was still running: {app.value_words(name, value)}')
    if app.words:
        print('Kept what was typed for a new thread: /new brings it back')
    if app.starting:
        print('The new thread was still starting. cc-t3-ui carries on with it')
    elif app.thread:
        print(f'Detached. The thread stays in T3: cc-t3-ui {app.thread.id}')


if __name__ == '__main__':
    main()
