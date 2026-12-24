"""Which T3 thread a terminal pane shows, for the fleet: cc-roster, wz, the restart.

A file of its own per pane and never ~/.claude/wezterm-sessions: whoever reads that one
starts `claude --resume` on what it finds, a second writer on a conversation T3 owns.

Whose state counts is settled in join() and nowhere else."""
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from codex_fleet import BIN, CC, ID, check, process, read
from t3_view import clean, epoch, fold, shell_state

PANES = CC/'fleet/t3-panes'  # <pane>.json, there while a UI shows a thread in that pane
THREADS = CC/'fleet/t3-threads'  # <sid>.json, kept: a session T3 owns is not resumed natively
SWITCH = Path.home()/'.config/wezterm/t3-send'  # what a plain wz send does, see docs/tools.md
HOWS = ('step', 'turn', 'bundle')
BEAT = 20
OLD = 3 * BEAT + 15
# T3's words to the registry's
STATES = {'working': 'busy', 'asking': 'waiting', 'parked': 'shell', 'errored': 'errored',
          'idle': 'idle'}


def now():
    return int(time.time() * 1000)


def load(path):
    try:
        r = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) else None


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}')
    tmp.write_text(json.dumps(value))
    os.replace(tmp, path)


def valid(r):
    """Its UI runs, and in a terminal. One that outlived its pane has lost the terminal, and
    the pane's number may be another's by now"""
    try:
        p = process(r['pid'])
        return bool(p and p['start'] == r['start'] and p['foreground'] and r['thread']
                    and (r['sid'] is None or ID.fullmatch(r['sid'])))
    except (KeyError, TypeError, ValueError):
        return False


def links():
    """The longest open first, so that two panes on one thread have a settled order"""
    found = [r for f in PANES.glob('*.json') if (r := load(f)) and valid(r)
             and f.stem == str(r.get('pane'))]
    return sorted(found, key=lambda r: (r['opened'], int(r['pane'])))


def at_pane(pane):
    r = load(PANES/f'{pane}.json') if str(pane).isdigit() else None
    return r if r and valid(r) else None


def showing(sid):
    return next((r for r in links() if r['sid'] == sid), None)


def known(sid):
    """The thread of a session T3 owns, with or without a UI on it"""
    return load(THREADS/f'{sid}.json') if ID.fullmatch(sid) else None


def owned(sid):
    """As known(), also a thread that no UI has shown: one an agent started has no record yet"""
    if not ID.fullmatch(sid) or known(sid):
        return known(sid)
    try:
        rows = subprocess.run([BIN/'cc-t3', 'list'], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=10).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    for thread, own, name, _, account, cwd, *_ in (r.split('\t') for r in rows if r.count('\t') > 5):
        if own == sid:
            save(THREADS/f'{sid}.json', dict(
                thread=thread, sid=sid, name=name, cwd=cwd,
                driver='codex' if account == 'codex' else 'claudeAgent'))
    return known(sid)


def t3_wrote(sid):
    """Whether T3's agent was the last to write the transcript. Also a thread no UI has shown,
    which known() cannot know"""
    path = next((CC/'projects').glob(f'*/{sid}.jsonl'), None)
    try:
        with path.open('rb') as f:
            f.seek(max(path.stat().st_size - (1 << 20), 0))
            found = re.findall(rb'"entrypoint":\s*"([^"]*)"', f.read())
    except (OSError, AttributeError):
        return False
    return bool(found) and found[-1] == b't3-code'


def heard(sid, text, since):
    """Whether a Claude session has this in its transcript, from then on"""
    path = next((CC/'projects').glob(f'*/{sid}.jsonl'), None)
    try:
        with path.open('rb') as f:
            f.seek(max(path.stat().st_size - (4 << 20), 0))
            rows = [row for row in f if b'"user"' in row or b'"queued_command"' in row]
    except (OSError, AttributeError):
        return False

    def lines(text):
        return '\n' + '\n'.join(line.strip() for line in text.strip().split('\n')) + '\n'
    for row in rows:
        try:
            r = json.loads(row)
        except ValueError:
            continue
        said = r.get('type') == 'user' and (r.get('message') or {}).get('content') or \
            r.get('type') == 'attachment' and (r.get('attachment') or {}).get('prompt') or ''
        if isinstance(said, list):
            said = '\n'.join(b.get('text') or '' for b in said if isinstance(b, dict))
        # Claude puts several that waited into one
        if lines(text) in lines(said) and epoch(r.get('timestamp')) >= since:
            return True
    return False


def unread(sid, given, wait=2.5):
    """Which of (text, since) Claude has not taken in, since None where T3 is sure of it. T3
    calls a message cancelled when its turn is stopped first, but Claude goes on to it by itself
    till T3 ends it 2 s later: the answer is cut, the message is in the conversation"""
    end = time.time() + wait
    while True:
        late = [g for g in given if g[1] is not None and not heard(sid, *g)]
        if not late or time.time() > end:
            return [g[0] for g in given if g[1] is None or g in late]
        time.sleep(.05)


def me():
    """The T3 agent this shell belongs to, {} outside T3: thread, sid, name and the pane that
    shows it, '-' for none. T3 is asked about a thread no UI shows"""
    thread = os.getenv('T3CODE_THREAD_ID', '')
    sid = os.getenv('CLAUDE_CODE_SESSION_ID') or os.getenv('CODEX_THREAD_ID') or ''
    if not thread or not ID.fullmatch(sid):
        return {}
    link = next((r for r in links() if r['thread'] == thread), None)
    r = link
    if not r:
        # Renamed in T3 since a UI last showed it, the record has a name others may use now
        from t3_client import T3Error
        r = known(sid)
        try:
            with asking() as t3:
                t = t3.shell.threads[thread]
                new = dict(r or {}, thread=thread, sid=sid, name=named(t),
                           driver='codex' if os.getenv('CODEX_THREAD_ID') else 'claudeAgent',
                           cwd=t.get('worktreePath') or (r or {}).get('cwd') or os.getcwd())
            if new != r:
                save(THREADS/f'{sid}.json', new)
            r = new
        except (T3Error, OSError, KeyError):
            if not r:
                raise
    return dict(r, sid=sid, pane=str(link['pane']) if link else '-', name=fold(r['name']))


def join(rows):
    """The registry's rows with a pane for each thread a UI shows.

    The registry wins while T3 has a live Claude on the thread. The link's own state stands in
    only where the registry has nothing to say: T3 let an idle Claude go, or it is Codex. It
    is `unknown`, never idle, once the UI has lost T3 or stopped writing.

    A thread in two panes is one row, in the pane opened first; the others are `t3only`, for
    readers by pane. So is a thread with no session yet, and one a terminal has open too: that
    terminal is the session's own row."""
    rows, more = list(rows), []
    own = {r['sessionId']: r for r in rows if r.get('entrypoint') != 't3-code'}
    t3s = {r['sessionId']: r for r in rows if r.get('entrypoint') == 't3-code'}
    shown = set()
    for link in links():
        sid, r = link['sid'], t3s.get(link['sid'])
        late = now() - link['at'] > OLD * 1000
        row = dict(pid=link['pid'], sessionId=sid or '-', name=link['name'], cwd=link['cwd'],
                   status='unknown' if late else link['state'], statusUpdatedAt=link['seen'],
                   startedAt=link['opened'], fleetPane=str(link['pane']), t3=link['thread'],
                   entrypoint='t3-code')
        if r:
            row.update({k: r[k] for k in ('status', 'waitingFor', 'statusUpdatedAt') if k in r})
            # The name Claude gave itself still finds it
            row['formerNames'] = [dict(sessionId=sid, name=r['name'])] if r.get('name') else []
        if not sid or sid in own or sid in shown:
            row['t3only'] = True
        elif r:
            rows.remove(r)
        shown.add(sid)
        more.append(row)
    for r in rows:
        # Its pane was closed in mid-turn: the thread's title is still the name it goes by
        if r.get('entrypoint') == 't3-code' and (past := known(r['sessionId'])):
            r['formerNames'] = [dict(sessionId=r['sessionId'], name=r.get('name', ''))]
            r['name'] = past['name']
    return rows + more


# the UI's side

class Pane:
    """What this terminal shows, kept on disk for as long as it does.

        link = t3_link.Pane(client, shell, args.thread)
        link.connect()              instead of client.start(): waits for T3
        link.show(thread)           whenever the thread or its state may have changed
        link.close()

    show() only compares, so it can be called for every event. A thread of its own writes."""

    def __init__(self, client, shell=None, want=None, pane=None):
        self.client, self.shell = client, shell
        self.pane = os.getenv('WEZTERM_PANE', '') if pane is None else str(pane)
        self.path = PANES/f'{self.pane}.json'
        self.me = process(os.getpid()) or {}
        self.opened = now()
        self.wanted = self.written = self.tinted = None
        self.lock = threading.Lock()
        self.wake, self.closed = threading.Event(), threading.Event()
        self.writer = None
        home = str(os.getenv('T3CODE_HOME') or Path.home()/'.t3')
        if self.pane.isdigit() and client.base == home and not os.getenv('TMUX') and self.me.get('foreground'):
            if want and re.match(r'(thread|mcp):', want):
                past = next((r for f in THREADS.glob('*.json') if (r := load(f))
                             and r.get('thread') == want), {})
                self.put(want, past.get('sid'), past.get('driver', ''),
                         past.get('name', ''), past.get('cwd', ''), 'unknown', self.opened)
            self.writer = threading.Thread(target=self.write, daemon=True)
            self.writer.start()

    def connect(self, waits=lambda: None):
        """T3 may start after a restart brings this pane back. Never a reason for Claude"""
        from t3_client import Unsent, runtime
        said = ''
        while True:
            try:
                # A port first: start() has the t3 command make a login each time
                at = urlsplit(runtime(self.client.base)['origin'])
                socket.create_connection((at.hostname, at.port), 3).close()
                return self.client.start()
            except (Unsent, OSError) as error:
                self.client.closed.clear()
                why = str(error) if isinstance(error, Unsent) else 'T3 Code is not running'
                if why != said:
                    print(f'{why}. Waiting for it, ctrl-c leaves', flush=True)
                    said = why
                    waits()
                time.sleep(2)

    def show(self, thread, top=None):
        """top: the row of the thread it works for, if a subagent is on the screen. The pane
        stays that one's: a subagent is not in the fleet"""
        if not self.writer:
            return
        if top and thread:
            self.stay(top)
        elif not thread or not thread.id.startswith(('thread:', 'mcp:')):
            self.wanted = None
        elif thread.loaded:
            t = thread.thread
            project = (self.shell.projects if self.shell else {}).get(t.get('projectId'), {})
            up = self.client.link_up.is_set() and not thread.ended
            self.put(thread.id, thread.sid(), thread.driver(), clean(t.get('title') or ''),
                     t.get('worktreePath') or project.get('workspaceRoot') or '',
                     STATES.get(thread.state(), 'unknown') if up else 'unknown',
                     int(thread.ran() * 1000) or self.opened)
        elif not self.wanted or self.wanted['thread'] != thread.id:
            self.put(thread.id, None, '', '', '', 'unknown', self.opened)
        if self.wanted != self.written:
            self.wake.set()

    def stay(self, row):
        had = self.wanted if self.wanted and self.wanted['thread'] == row['id'] else next((
            r for f in THREADS.glob('*.json') if (r := load(f)) and r.get('thread') == row['id']), {})
        state = shell_state(row)
        # What thread.state() goes by too. T3 counts those of delegate_task here only
        if state == 'idle' and any(not j['taskId'].startswith('node:delegated-task:')
                                   for j in row.get('pendingBackgroundTasks') or []):
            state = 'parked'
        self.put(row['id'], had.get('sid'), had.get('driver', ''), clean(row.get('title') or ''),
                 had.get('cwd', ''), STATES[state] if self.client.link_up.is_set() else 'unknown',
                 max(had.get('seen', self.opened),
                     int(epoch(row.get('latestRunCompletedAt')) * 1000)))

    def put(self, thread, sid, driver, name, cwd, state, seen):
        name = re.sub(r'\s+', ' ', name).strip() or 't3-' + thread[-6:]
        self.wanted = dict(thread=thread, sid=sid if sid and ID.fullmatch(sid) else None,
                           driver=driver, name=name, cwd=cwd, state=state, seen=seen)

    def mine(self):
        r = load(self.path)
        return bool(r and r.get('pid') == os.getpid() and r.get('start') == self.me['start'])

    def own_terminal(self):
        """A UI some agent runs inside a pseudo-terminal inherits that agent's WEZTERM_PANE"""
        try:
            tty = os.ttyname(0)
        except OSError:
            return False
        if os.getenv('SSH_TTY'):
            return os.environ['SSH_TTY'] == tty
        try:
            out = subprocess.run([BIN/'wzcli', 'list', '--format', 'json'], timeout=8, text=True,
                                 capture_output=True, stdin=subprocess.DEVNULL).stdout
            here = next(p for p in json.loads(out) if str(p['pane_id']) == self.pane)
        except (OSError, ValueError, StopIteration, subprocess.TimeoutExpired):
            return None
        if here.get('tty_name'):
            return here['tty_name'] == tty
        # A pane of the Windows GUI names no terminal. Its session map does, by its owner
        owner = read(CC/'wezterm-sessions'/self.pane)
        for f in (CC/'sessions').glob('*.json'):
            r = load(f) or {}
            if owner and r.get('sessionId') == owner and (process(r.get('pid')) or {}).get(
                    'foreground'):
                return False
        return True

    def write(self):
        ours = None
        for f in PANES.glob('*.json'):  # left by a kill, or by the panes before a restart
            if f != self.path and not valid(load(f) or {}):
                f.unlink(missing_ok=True)
        while not self.closed.is_set():
            if ours is None:
                ours = self.own_terminal()
            if ours is False:
                return
            self.wake.clear()
            # Unanswered counts as ours: another reason to refuse comes with the next beat
            with self.lock:
                if not self.closed.is_set():
                    try:
                        self.sync()
                    except OSError:
                        self.written = None
            self.tint()
            self.wake.wait(BEAT)

    def tint(self):
        """The pane in its session's colour. No SessionStart hook does it: T3's agent has no
        terminal"""
        sid = (self.written or {}).get('sid')
        if sid and sid != self.tinted and not self.closed.is_set():
            self.tinted = sid
            try:
                subprocess.run([BIN/'cc-tint'], input=json.dumps({'session_id': sid}), text=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                pass

    def sync(self):
        want = self.wanted
        if not want or not (process(os.getpid()) or {}).get('foreground'):
            return self.remove()
        had = load(self.path)
        if had and not self.mine() and valid(had):
            return
        up = self.client.link_up.is_set()
        state = want['state'] if up else 'unknown'
        save(self.path, dict(want, state=state, v=1, pane=int(self.pane), pid=os.getpid(),
                             start=self.me['start'], opened=self.opened, at=now()))
        if want['sid'] and want['cwd'] and (not self.written or any(
                self.written[k] != want[k] for k in ('sid', 'name'))):
            save(THREADS/f"{want['sid']}.json",
                 {k: want[k] for k in ('thread', 'sid', 'driver', 'name', 'cwd')})
        self.written = want

    def remove(self):
        if self.mine():
            self.path.unlink(missing_ok=True)
        self.written = None

    def close(self):
        self.closed.set()
        self.wake.set()
        if self.writer:
            with self.lock:
                self.remove()


# wz send, last and wait

def named(t):
    return re.sub(r'\s+', ' ', clean(t.get('title') or '')).strip() or 't3-' + t['id'][-6:]


def asking():
    from t3_spawn import T3
    return T3('wz')


def find(t3, want):
    """The thread behind a name, thread id or session id, with a pane or without. T3 is asked,
    never a record of ours, so an archived one is not found"""
    if not ID.fullmatch(want):
        return t3.thread(t3.shell.find(want)['id'])
    r = showing(want) or known(want)
    # T3's list has no session ids. One it has let go was busy lately
    for tid in [r['thread']] if r else [t['id'] for t in t3.shell.rows()[:30]]:
        t = t3.thread(tid)
        if t.sid() == want:
            return t
    raise ValueError(f'no T3 thread has the session {want}')


def handed_over(t3, tid, mid):
    """Whether the running turn gets the message. While one is still starting T3 queues it, and
    on request hands it over once that turn runs"""
    from t3_client import T3Error, wait_until

    def landed():
        t = t3.thread(tid)
        own = next((r for r in t.runs.values() if r.get('userMessageId') == mid), None)
        return (own or mid in t.messages) and (own, t.active())
    own, run = wait_until(landed, 5, 0.2) or ({}, None)
    if own is None:
        return True
    if not run or own.get('status') != 'queued':
        return False
    try:
        t3.client.command('queued-message.promote-to-steer', threadId=tid, queuedRunId=own['id'],
                          targetRunId=run['id'])
        return True
    except T3Error:
        return False


def handing_over(tid, sid):
    """What is said to a source now would be lost with it, and what is said to the one that
    takes over is not for before it has"""
    root = Path.home()/'.codex/fleet'
    if (root/'transfers'/sid).exists() or (root/'into-t3'/f'{sid}.json').exists():
        return True
    for path in (root/'transfers').glob('*'):
        with contextlib.suppress(OSError, ValueError):
            e = json.loads(path.read_text())
            if e.get('thread') == tid and e.get('state') != 'accepted':
                return True
    return False


def promise_running(t3, tid, mid, name):
    """Whoever started the thread hears of a turn it gave more work to, once"""
    import t3_spawn
    t = t3.thread(tid)
    run = t.active() or t.runs.get((t.messages.get(mid) or {}).get('runId')) or {}
    first = run.get('userMessageId')
    if first and not (t3_spawn.pending()/f'{first}.json').exists():
        return t3_spawn.promise(tid, first, name)


def how(thread, name):
    """Read at each send, so that a trial needs no release. A line is a word of HOWS and whom it
    is for, by name or thread id; nobody means everyone, and a line that names wins"""
    try:
        lines = [x.split('#')[0].lower().split() for x in SWITCH.read_text().splitlines()]
    except FileNotFoundError:
        return HOWS[0]
    except (OSError, ValueError) as error:
        print(f'{SWITCH}: {error}, so {HOWS[0]}', file=sys.stderr)
        return HOWS[0]
    all_, mine = HOWS[0], None
    for word, *who in filter(None, lines):
        if word not in HOWS:
            print(f"{SWITCH}: '{word}' is none of {', '.join(HOWS)}, line ignored", file=sys.stderr)
        elif not who:
            all_ = word
        elif {thread.lower(), name.lower()} & set(who):
            mine = word
    return mine or all_


def deliver(want, sid, text, allow_cold=False, mid=None, idle=False, t3=None, now=False,
            plain=False):
    """One turn, queued by T3, or part of the one that waits. Never keys: the box may hold
    Jacob's draft. With a `mid` of the caller's the same message may be sent again: T3 takes
    it once, as a turn of its own. With `now` a running turn is given it. A `plain` one goes
    as the switch says"""
    import t3_safety
    import t3_spawn
    from messaging import attributed
    from t3_client import Uncertain, Unsent, message, new_id
    check(text.strip(), 'empty message')
    text = attributed(text)
    with contextlib.nullcontext(t3) if t3 else asking() as t3:
        t, client = find(t3, want), t3.client
        thread, name = t.id, fold(named(t.thread))
        check(sid in ('', '-', t.sid()), 'the thread has moved to another session, try again')
        t3_safety.guard(t, allow_cold)()
        check(not idle or t.state() == 'idle' and not t.queued(), f'{name} is not idle')
        # Unsigned is Jacob at a shell, or the Mac: never held back or joined for a trial
        signed = text.startswith('[from ')
        way = (how(thread, name) if signed else HOWS[0]) if plain else ''
        now = now or way == HOWS[0]
        # Below an agent's message Jacob's words would read as the agent's
        joins = signed and not mid and way != 'turn'
        # Its id tells later ones whether they may join it
        mid = mid or new_id(t3_spawn.PLAIN[0] if joins else 'one-')
        # A command is only one at the start of a turn
        now = bool(now and t.active() and not t.pending() and not t.compacting()
                   and not text.startswith('/') and not handing_over(thread, t.sid() or '-'))
        unsure = 'T3 has not confirmed it, check the thread before resending'
        promised = None if now else t3_spawn.promise(thread, mid, name)
        with t3_spawn.alone(thread) if joins and not now else contextlib.nullcontext():
            try:
                into = joins and not now and t3_spawn.add(t3, thread, mid, text)
            except Uncertain:
                raise ValueError(unsure) from None
            if into:
                if promised:
                    # The turn has one end, told of once
                    promised.unlink(missing_ok=True)
                    if not (t3_spawn.pending()/f'{into}.json').exists():
                        t3_spawn.promise(thread, into, name)
                    t3_spawn.start_watch()
                return name + ': added to the message that waits as its next turn'
            # After a stop or a restart of T3. It takes this message for the user's, whoever
            # sends it, and with one of those it lets all of them go: what Jacob typed as well
            held = sum(bool(r.get('queueHeld')) for r in t.queued())
            deadline, sent = time.monotonic() + 20, False
            while not sent:
                try:
                    # The same command id each time, so T3 takes it once
                    message(client, thread, mid, text, 'wz:' + mid,
                            **({'deliveryIntent': 'auto'} if now else {}))
                    sent = True
                except (Uncertain, Unsent):
                    check(time.monotonic() < deadline, unsure)
                    time.sleep(0.5)
        if now:
            if handed_over(t3, thread, mid):
                if promise_running(t3, thread, mid, name):
                    t3_spawn.start_watch()
                return name + ': given to the turn it is on'
            promised = t3_spawn.promise(thread, mid, name)
        if promised:
            t3_spawn.start_watch()
        said = 'queued as its next turn' if t.active() or t.pending() else 'given to T3 as a turn'
        if held:
            said += f' · the {held} held in its queue go on after it'
        return f'{name}: {said}'


def last(want, as_json=False):
    """What the thread's newest turn said, in the shape of `wz last`"""
    with asking() as t3:
        t = find(t3, want)
        full = t3.whole(t.id)
    run = next((r for r in reversed(full.ordered()) if r['status'] not in ('queued', 'rolled_back')),
               {})
    said = [i for i in full.items() if i['type'] == 'assistant_message' and i.get('text')]
    now_said = [i for i in said if i.get('runId') == run.get('id')]
    reply = (now_said or said or [{}])[-1]
    text = clean(reply.get('text') or '', raw=True).rstrip()
    done = run.get('status') == 'completed' and full.state() == 'idle' and bool(now_said)
    state = STATES.get(full.state(), 'unknown')
    name = fold(named(full.thread))
    if as_json:
        print(json.dumps(dict(sid=full.sid(), name=name, state=state, text=text,
                              reply_time=reply.get('completedAt') or reply.get('updatedAt') or '',
                              turn_finished=done, ends_in_question=text.endswith('?'),
                              thread=full.id), ensure_ascii=False))
        return
    print(f'{name}  {state}' + ('  · turn finished' if done else '  · previous turn'
                                if said and not now_said else '')
          + ('  · ends in a question' if text.endswith('?') else ''), text, sep='\n\n')


def wait(want, state, seconds):
    """`finished` is the end of the newest turn, as for a Codex in a terminal"""
    end = time.monotonic() + int(seconds)
    with asking() as t3:
        tid = find(t3, want).id
        while True:
            t3.news.clear()
            t = t3.thread(tid)
            at, ran = STATES.get(t.state(), 'unknown'), t.last_status()
            if state != 'finished':
                if at.startswith(state):
                    return at
            elif at in ('idle', 'errored') and not t.queued() and t.runs:
                check(ran == 'completed', f'its turn did not finish: {ran}')
                return 'finished'
            left = end - time.monotonic()
            check(left > 0, f'timed out after {seconds}s, it is {at}')
            t3.news.wait(min(left, 2))


def main(op, *a):
    """For the scripts, through `cc-codex t3`. Prints thread, sid, driver, pane, name, cwd"""
    if op in ('send', 'stop', 'last', 'wait'):
        from t3_client import T3Error
        from t3_safety import Refused
        try:
            if op == 'send':
                print(deliver(a[0], a[1], a[4], a[3] == 'force', now=a[3] == 'now',
                              plain=a[3] == 'message'))
            elif op == 'stop':
                from t3_stop import stop
                print(stop(a[0], a[1], a[3], a[4]))
            elif op == 'last':
                last(a[0], a[1:] == ('--json',))
            else:
                print(wait(*a))
        except (T3Error, Refused, ValueError, OSError, subprocess.CalledProcessError) as error:
            said = f'refused, nothing typed into {a[2]}: ' if op in ('send', 'stop') else ''
            raise ValueError(f'{said}{error}') from None
        return
    if op == 'find':
        with asking() as t3:
            t = find(t3, *a)
            found = [dict(thread=t.id, sid=t.sid(), driver=t.driver(), name=fold(named(t.thread)),
                          cwd=t.thread.get('worktreePath') or '')]
    elif op == 'me':
        found = [r for r in [me()] if r]
    elif op == 'panes':
        found = links()
    else:
        look = {'pane': at_pane, 'showing': showing, 'known': known, 'owned': owned}[op]
        found = [r for r in [look(*a)] if r]
    for r in found:
        print(r['thread'], r['sid'] or '-', r['driver'] or '-', r.get('pane', '-'), r['name'],
              r['cwd'] or '-', sep='\t')
    if not found:
        sys.exit(1)
