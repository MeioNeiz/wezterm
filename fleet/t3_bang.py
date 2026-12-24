"""`!` first in the box: a command run here, in the thread's folder. A part of t3_ui.App.

T3 has no call for it, so the window runs it. What came of it waits here, on disk with the
draft, and goes ahead of the words of the next message, in the tags Claude Code has for it. From
then on it is part of that message: T3 has it once, and every window draws it from there.

The `!` stays in the text, so a draft, undo, vim and up know nothing of a mode."""
import fcntl
import json
import os
import re
import select
import signal
import stat
import subprocess
import threading
import time

from t3_client import new_id
from t3_images import MARK
from t3_paste import shortened
from t3_setup import is_command
from t3_view import (
    DIM, FAINT, RED, RESET, SKIP, TEAL, TEXT, USER_BG, YELLOW, aside, chop, clean, draw,
    fit, flow, from_agent, spell, tabs, trim, user_block, width, wrap)

HEAD, TAIL = 8_000, 22_000  # bytes kept of an output: errors come last
ALONG = 60_000  # characters of output with one message, whatever the number of commands
PATIENCE = 2  # s from asking a command to end to killing it
AGAIN = .8  # s in which one more esc still belongs to the one that stopped it
LINGER = .3  # s to read on once the shell is over: something it left behind may have its output
FIRST, LAST = 3, 5  # lines shown
BLOCK = re.compile(r'<bash-input>(.*?)</bash-input>\n<bash-stdout>(.*?)</bash-stdout>\n'
                   r'<bash-exit-code>(.*?)</bash-exit-code>\n*', re.S)
PICTURE = re.compile(r'!\[[^\]\n]*\]\(')  # Markdown's. No shell takes a [ ] with a ( after it
TITLE = re.compile(rb'\x1b\][^\x07\x1b\r\n]*(\x07|\x1b\\)?')
UNKNOWN = dict(output='', code='not known: its window closed first')
DRAINS = 'CC_T3_UI_DRAINS'  # what is still read across a restart of the window
LEFT_OUT = re.compile(r'\[… ([\d,]+) lines left out …\]')


# as text

def is_shell(text):
    return text.startswith('!') and not PICTURE.match(text)


def shut(text):
    return re.sub(r'<(\\*)/bash-', r'<\\\1/bash-', text)


def opened(text):
    return re.sub(r'<\\(\\*)/bash-', r'<\1/bash-', text)


def parted(text):
    """(the commands in front of a message, its own words)"""
    text, at, found = text or '', 0, []
    while m := BLOCK.match(text, at):
        found.append(dict(zip(('command', 'output', 'code'), map(opened, m.groups()))))
        at = m.end()
    return found, text[at:]


def words_of(text):
    """What was typed of a message, so that it is one again in the box and not a command"""
    ran, words = parted(text)
    return ' ' * is_shell(words) + words


def typed_of(text):
    """All that was typed for it"""
    return [*('!' + r['command'] for r in parted(text)[0]), words_of(text)]


def shorter(text, limit):
    if len(text) <= limit:
        return text
    head = limit // 4
    return f'{text[:head]}\n[… more left out …]\n{text[head - limit:]}'


def along(rows, words=''):
    each = ALONG // max(len(rows), 1)
    return ''.join(
        f"<bash-input>{shut(r['command'])}</bash-input>\n"
        f"<bash-stdout>{shut(shorter(r['output'], each))}</bash-stdout>\n"
        f"<bash-exit-code>{r['code']}</bash-exit-code>\n" for r in rows) + '\n' * bool(rows) + words


def plain(raw, size=0):
    """Output as a terminal would leave it, without what could move the cursor or colour"""
    # A title that is never ended would take all that follows with it
    text = TITLE.sub(b'', raw).decode('utf-8', 'replace')
    nul, bad = text.count('\0'), text.count('\ufffd')
    if nul + bad > 8 and (nul > len(text) / 20 or bad > len(text) / 5):
        return f'[binary output, {max(size, len(raw)):,} bytes, left out]'
    text = text.replace('\0', ' ').replace('\r\n', '\n')
    # A progress bar writes over its line
    text = '\n'.join(line.rstrip('\r').rsplit('\r', 1)[-1] for line in text.split('\n'))
    return MARK.sub('\ufffd', clean(text, raw=True)).strip('\n')


DRAINED = set()  # pipes read only so that what still writes there does not die of a closed one


def drain(fd):
    DRAINED.add(fd)
    try:
        while os.read(fd, 1 << 16):
            time.sleep(.01)
    except OSError:
        pass
    DRAINED.discard(fd)
    os.close(fd)


def keep_drains():
    """For a restart: this process goes on under another program"""
    kept = []
    for fd in list(DRAINED):
        try:
            os.set_inheritable(fd, True)
            kept.append(str(fd))
        except OSError:
            pass  # its last writer has just ended
    os.environ[DRAINS] = ','.join(kept)


class Command:
    """One that runs, in a session of its own: no terminal, so it cannot take the keyboard, and
    all it starts can be stopped with it"""

    def __init__(self, command, folder, over):
        self.over, self.began, self.secs = over, time.monotonic(), 0
        self.head, self.tail, self.size, self.breaks = b'', b'', 0, 0
        self.stopping, self.killed, self.done = 0, 0, threading.Event()
        self.gone = self.left = False  # all of it, or what even KILL did not end
        self.lock = threading.Lock()
        self.process = subprocess.Popen(
            [os.getenv('SHELL') or '/bin/bash', '-c', command], cwd=folder,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True,
            env=dict(os.environ, TERM='dumb', PAGER='cat', GIT_PAGER='cat'))
        threading.Thread(target=self.follow, daemon=True).start()

    def add(self, data):
        with self.lock:
            self.size += len(data)
            self.breaks += data.count(b'\n')
            room = HEAD - len(self.head)
            if room > 0:
                self.head, data = self.head + data[:room], data[room:]
            self.tail = (self.tail + data)[-TAIL:]

    def output(self):
        with self.lock:
            head, tail, size, breaks = self.head, self.tail, self.size, self.breaks
        if len(head) + len(tail) == size:
            return plain(head + tail)
        head = head[:head.rfind(b'\n') + 1] or head
        tail = tail[tail.find(b'\n') + 1:] or tail
        lost = breaks - head.count(b'\n') - tail.count(b'\n')
        both = plain(head + tail, size)
        if both.startswith('[binary output'):
            return both
        return f'{plain(head)}\n[… {lost:,} lines left out …]\n{plain(tail)}'

    def signal(self, sig):
        """To all it started: the shell may be over long before them. Never once the group was
        seen empty, as its number may be another's from then on"""
        if self.gone or self.done.is_set():
            return
        try:
            os.killpg(self.process.pid, sig)
        except ProcessLookupError:
            self.gone = True
        except OSError:
            pass

    def lasts(self):
        """Whether it was stopped and some of it is still there"""
        if not self.stopping:
            return False
        self.signal(0)
        self.left = not self.gone and bool(self.killed) and \
            time.monotonic() - self.killed > PATIENCE
        return not self.gone and not self.left

    def stop(self):
        if not self.stopping:
            self.stopping = time.monotonic()
            self.signal(signal.SIGTERM)

    def insist(self):
        if self.stopping and not self.killed and time.monotonic() - self.stopping > PATIENCE:
            self.kill()

    def kill(self):
        self.killed = time.monotonic()
        self.stopping = self.stopping or self.killed
        self.signal(signal.SIGKILL)

    def follow(self):
        fd, ended, still = self.process.stdout.fileno(), 0, True
        while still:
            self.insist()
            if self.process.poll() is not None and not self.lasts():
                ended = ended or time.monotonic()
                if time.monotonic() - ended > LINGER:
                    break
            if select.select([fd], [], [], .05)[0]:
                data = os.read(fd, 1 << 16)
                still = bool(data)
                self.add(data)
                if len(data) == 1 << 16:
                    time.sleep(.002)  # one that never stops writing leaves the window its turn
        while self.process.poll() is None or self.lasts():
            self.insist()
            time.sleep(.05)
        self.secs = time.monotonic() - self.began
        self.done.set()
        self.over()
        left = os.dup(fd) if still else None
        self.process.stdout.close()
        if still:
            drain(left)


# in the window

def output_rows(r, limit, expanded):
    lines, room = r['output'].split('\n') if r['output'] else [], max(limit - 5, 4)
    if expanded:
        rows = [row for line in lines for row in chop(tabs(line), room)]
    else:
        first = 0 if r.get('state') == 'running' else FIRST
        hidden = lines[first:-LAST] if len(lines) > first + LAST + 1 else []
        rows = [trim(tabs(line), room) for line in lines]
        if hidden:
            n = sum(int(m[1].replace(',', '')) if (m := LEFT_OUT.fullmatch(x)) else 1
                    for x in hidden)
            word = f'… {n:,} {"earlier" if not first else "more"} lines, ctrl-o'
            rows[first:-LAST] = [f'{SKIP}{FAINT}{fit(word, room)}']
    return rows


def command_rows(r, limit, expanded=False, note='', colour=FAINT):
    """A command, what it wrote, and how it ended. Any of it may be from a message, so of anyone"""
    r = dict(r, output=clean(r['output'], raw=True), code=flow(clean(r['code'])))
    words = wrap(tabs(clean(r['command'], raw=True)), limit - 4)
    out = [f'{USER_BG}{TEAL}{aside("! " if i == 0 else "  ")}{TEXT}{row}'
           f'{aside(" " * (limit - 2 - width(row)))}{RESET}' for i, row in enumerate(words)]
    for i, row in enumerate(output_rows(r, limit, expanded)):
        skip = SKIP * row.startswith(SKIP)
        out.append(f'{skip}{aside("  ⎿  " if i == 0 else "     ")}{DIM}{row.removeprefix(SKIP)}'
                   f'{RESET}')
    running, code = r.get('state') == 'running', r.get('code') or ''
    ended = '' if running or code == '0' else f'exit {code}' if code.isdigit() or \
        code[:1] == '-' else code
    if not running and not r['output'] and not ended:
        ended = 'No output'
    if ended or note:
        room, mark = limit - 5, RED if ended != 'No output' else FAINT
        ended = fit(ended, room)
        note = fit(' · ' * bool(ended and note) + note, room - width(ended))
        out.append(f'{SKIP}  {FAINT}⎿  {mark}{ended}{colour}{note}{RESET}')
    return out


class Bang:
    def setup_bang(self):
        self.ran = []  # of the open thread: what no message has taken along yet, as on disk
        self.ran_away = {}  # by thread, of those left what their file does not have
        self.commands_on = {}  # by its id, each that runs
        self.command_stopped = self.results_looked = 0
        for fd in filter(str.isdigit, os.environ.pop(DRAINS, '').split(',')):
            fd = int(fd)
            try:
                # Closed if its last writer ended just before the restart, and the number may be
                # another file's by now
                if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                    continue
                os.set_inheritable(fd, False)
            except OSError:
                continue
            threading.Thread(target=drain, args=(fd,), daemon=True).start()

    def in_shell(self):
        return bool(self.thread) and not self.recipient and is_shell(self.editor.text)

    def command_on(self):
        """The one that runs in the open thread"""
        return next((r for r in self.ran if r['id'] in self.commands_on), None)

    def no_command(self, command):
        """Why it is not run now, or ''"""
        t = self.thread
        if self.demo:
            return 'Not in the demo'
        if self.starting or not t.loaded:
            return 'Once the thread is there, enter runs this'
        if t.ended:
            return t.ended
        if self.going and self.going_in == t.id:
            return self.going + ' then enter runs this'
        if MARK.search(command):
            return 'A command cannot have an image'
        if not command.strip():
            return 'Type a command after the !'
        if self.command_on():
            return 'One command at a time · esc stops the one that runs'
        folder = self.running_in()[1]
        return '' if folder and os.path.isdir(folder) else f'Not run, no such folder: {folder}'

    def run_typed(self):
        command, t = self.editor.text[1:].strip(), self.thread
        if self.repeats or self.only_reads():  # the enter that chose it in ctrl-r, held
            return
        why, rid = self.no_command(command), 'shell:' + new_id()
        if not why:
            result = None
            try:
                result = self.hold_result(rid)
                self.commands_on[rid] = Command(
                    command, self.running_in()[1],
                    lambda: self.post(('done', self.command_over, rid)))
                self.commands_on[rid].result = result
            except (OSError, ValueError) as error:
                why = f'Not run: {error}'
                if result:
                    result.close()
                    self.result_path(rid).unlink()
        if why:
            self.say(why)
            return
        items = t.items()
        self.lay_by()
        self.taken = None
        self.editor.set('')
        self.ran.append(dict(id=rid, type='shell', command=command, output='', code='',
                             state='running', at=time.time(), mid=None,
                             after=items[-1]['id'] if items else ''))
        self.save()
        self.follow, self.unseen = True, 0

    def no_thread_yet(self, text):
        """Whether a new thread would start with a command as its first message"""
        if is_shell(text):
            self.say('A command needs a thread: start it first · a space before the ! sends it')
        return is_shell(text)

    # while it runs, and after

    def rows_with(self, rid):
        """(its thread, None for the open one, and that one's rows)"""
        return next(((tid, rows) for tid, rows in ((None, self.ran), *self.ran_away.items())
                     if any(r['id'] == rid for r in rows)), (None, []))

    def became(self, rows, rid, **now):
        """Another object, as the drawn lines are kept by it"""
        for i, r in enumerate(rows):
            if r['id'] == rid:
                rows[i] = dict(r, **now)
                self.dirty = True

    def command_over(self, rid, closing=False):
        on = self.commands_on.pop(rid, None)
        if not on:
            return
        tid, rows = self.rows_with(rid)
        after = spell(on.secs or time.monotonic() - on.began)
        code = f'stopped as the window closed, after {after}' if closing else \
            f'stopped by the user after {after}, but some of it still runs' if on.left else \
            f'stopped by the user after {after}' if on.stopping else str(on.process.returncode)
        now = dict(output=on.output(), code=code)
        self.became(rows, rid, state='done', result=True, **now)
        if not tid and not closing:
            self.command_stopped = time.monotonic()  # an esc on its way was for it
        try:
            on.result.write(json.dumps(now))
            on.result.flush()
            if tid and not self.ran_away[tid][0].get('alone'):
                del self.ran_away[tid]
        except OSError:
            pass  # still in memory
        finally:
            on.result.close()

    def mind_commands(self, now):
        """From the loop: what the one in sight has written so far"""
        if now - self.results_looked >= .5:
            self.results_looked = now
            self.mind_results()
        r = self.command_on()
        if not r:
            return
        on = self.commands_on[r['id']]
        seen = on.size, int(now)
        if r.get('seen') != seen and now - r.get('drawn', 0) >= .2:
            self.became(self.ran, r['id'], output=on.output(), seen=seen, drawn=now)

    def stop_command(self):
        """True when esc was for a command"""
        now, r = time.monotonic(), self.command_on()
        if r:
            self.commands_on[r['id']].stop()
            self.command_stopped = now
        # Pressed once too often it must not stop the agent's turn as well
        return bool(r) or now - self.command_stopped < AGAIN

    def bang_key(self, kind, value):
        if kind != 'key' or self.recipient or self.from_history() and value == 'esc':
            return False
        if value == 'esc' or value == 'c-c' and not self.editor.text:
            return self.stop_command()
        if value == 'tab' and self.in_shell():
            self.say('Enter runs it')
            return True
        return False

    def end_commands(self):
        """The window closes, and they with it, as in any terminal"""
        on = dict(self.commands_on)
        for c in on.values():
            c.stop()
        end = time.monotonic() + .5
        for c in on.values():
            if not c.done.wait(max(end - time.monotonic(), 0)):
                c.kill()
                c.done.wait(.3)
        for rid in on:
            self.command_over(rid, closing=True)

    # on disk, with the draft

    def ran_record(self):
        return [{k: '' if k == 'output' and r['state'] == 'running' else r[k]
                 for k in ('id', 'command', 'output', 'code', 'state', 'at', 'mid', 'after')}
                for r in self.ran]

    # Another window may have the thread, and its file, by the time a command ends. So the
    # result goes to a file of its own, locked by the window that runs it for as long as it does

    def result_path(self, rid):
        return self.cache_folder()/(re.sub(r'[^\w-]', '', rid) + '.ran')

    def hold_result(self, rid):
        path = self.result_path(rid)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        f = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), 'w')
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f

    def result(self, rid):
        """What came of a command. None while some window runs it"""
        try:
            with open(self.result_path(rid)) as f:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
                got = json.load(f)
                return dict(output=str(got['output']), code=str(got['code']))
        except BlockingIOError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            return UNKNOWN

    def mind_results(self):
        """Those of another window that ended, and the files no longer needed"""
        for r in list(self.ran):
            if r['state'] == 'running' and r['id'] not in self.commands_on:
                got = self.result(r['id'])
                if got:
                    self.became(self.ran, r['id'], state='done', result=True, **got)
        had = [r['id'] for r in self.ran if r.get('result')]
        if not had or not self.drafts.mine or self.posting or not self.thread.loaded:
            return
        try:
            self.save()
        except OSError:
            return
        for rid in had:
            self.result_path(rid).unlink(missing_ok=True)
            self.became(self.ran, rid, result=False)

    def ran_kept(self, kept):
        out = []
        for r in kept.get('ran') or []:
            try:
                r = dict(r, type='shell', command=r['command'], output=r['output'], id=r['id'])
                if r['state'] == 'running':
                    got = r['id'] not in self.commands_on and self.result(r['id'])
                    r.update(dict(got, state='done') if got else {})
                r['result'] = r['state'] != 'running' and self.result_path(r['id']).exists()
            except (KeyError, TypeError):
                continue
            out.append(r)
        return out

    def open_ran(self, tid, kept):
        self.ran = self.ran_joined(self.ran_kept(kept), self.ran_away.pop(tid, []))

    @staticmethod
    def ran_joined(kept, here):
        """With what is here instead of what the file says of the same command"""
        own = {r['id'] for r in here}
        return sorted([r for r in kept if r['id'] not in own] + here, key=lambda r: r['at'])

    def leave_ran(self):
        """After the draft is saved: a command goes on while another thread is open. The file
        has the others, unless it is another window's"""
        alone = not self.drafts.mine
        away = [dict(r, alone=alone) for r in self.ran if alone or r['id'] in self.commands_on]
        if away:
            self.ran_away[self.thread.id] = away
        self.ran = []

    # with a message

    def takes_along(self, text, mid):
        """What goes to T3 ahead of the words. Never before a /command: it has to come first"""
        rows = [r for r in self.ran if not r['mid'] and r['state'] != 'running']
        if not rows or is_command(text):
            return ''
        for r in rows:
            self.became(self.ran, r['id'], mid=mid)
        return along(rows)

    def ran_back(self, mid):
        """That message never left"""
        for r in [r for r in self.ran if r['mid'] == mid]:
            self.became(self.ran, r['id'], mid=None)

    def ran_with(self):
        """T3 has the message they went with, which has them from now on"""
        gone = [r for r in self.ran if r['mid'] and self.thread.has_message(r['mid'])]
        for r in gone:
            self.ran.remove(r)
            if r.get('result'):
                self.result_path(r['id']).unlink(missing_ok=True)
            if self.top[0] == r['id']:
                self.top = r['after'] or 0, 0

    def words_back(self, text):
        """A message T3 had comes back to the box: its commands wait again"""
        rows, words = parted(text)
        self.ran += [dict(r, id='shell:' + new_id(), type='shell', state='done', at=time.time(),
                          mid=None, after=None) for r in rows]
        return words_of(words)

    @staticmethod
    def is_typed(item, text):
        """Whether a sent message is what up has as this"""
        return text in (item.get('text'), words_of(item.get('text')))

    def typed_before(self):
        """Commands and messages, oldest first, each with the number of its message"""
        sent = self.sent()
        return [(i, 1, x) for i, text in enumerate(sent) for x in typed_of(text)], \
            [(self.given_count(), 0, '!' + r['command']) for r in self.ran]

    # drawn

    def with_ran(self, items):
        """In the talk where each was run, whatever the agent has written since"""
        if not self.ran:
            return items
        out, places = list(items), {}
        for i, item in enumerate(items):
            places[item['id']] = i + 1
        rows = sorted(((places.get(r['after'], 0 if r['after'] == '' else len(items)), n)
                       for n, r in enumerate(self.ran)), reverse=True)
        for at, n in rows:
            out.insert(at, self.ran[n])
        return out

    def ran_lines(self, item, limit):
        """A command, or a message with some ahead of it. None for any other item"""
        expanded = self.opened_up(item)
        if item['type'] == 'shell':
            if item['state'] == 'running' and item['id'] not in self.commands_on:
                return command_rows(item, limit, expanded, 'Another window runs it · what '
                                    'comes of it is shown once it ends', YELLOW)
            if item['state'] == 'running':
                return command_rows(item, limit, expanded, 'Running ' + spell(
                    time.time() - item['at']) + ' · esc stops it', YELLOW)
            return command_rows(item, limit, expanded,
                                'sent' if item['mid'] else 'goes with your next message')
        his = item['type'] == 'user_message' and not from_agent(item)
        ran, words = parted(item.get('text')) if his else ([], '')
        if not ran:
            return None
        return [row for r in ran for row in command_rows(r, limit, expanded)] + \
            draw(dict(item, text=words if expanded else shortened(words)), limit, expanded)

    @staticmethod
    def queued_lines(text, w):
        ran, words = parted(text)
        return [f'  {DIM}! {trim(flow(clean(r["command"])), w - 4)}{RESET}' for r in ran] + \
            user_block(shortened(words), w, DIM, DIM)

    def command_line(self, w):
        """Over the box, as the talk may have gone on below it"""
        r = self.command_on()
        if not r:
            return []
        word = 'stopping' if self.commands_on[r['id']].stopping else 'esc to stop'
        end = f' {spell(time.time() - r["at"])} · {word}'
        return [f'{TEAL}!{RESET} {DIM}{trim(flow(clean(r["command"])), max(w - 2 - len(end), 4))}'
                f'{FAINT}{end}{RESET}']

    def along_line(self, w):
        """Over the box too: the talk may have scrolled past what the agent is about to get"""
        rows = [r for r in self.ran if not r['mid'] and r['state'] != 'running']
        if not rows:
            return []
        end = f' · {"its output goes" if len(rows) == 1 else "their output goes"} along with ' \
            'your next message'
        what = flow(clean(rows[0]['command'])) if len(rows) == 1 else f'{len(rows)} commands'
        if w - 2 - width(end) < 8:
            what, end = fit(end[3:].capitalize(), w - 2), ''
        return [f'{TEAL}!{RESET} {DIM}{trim(what, w - 2 - width(end))}{TEAL}{end}{RESET}']

    def shell_words(self, w):
        folder = self.running_in()[1] or ''
        home = os.path.expanduser('~')
        where = '~' + folder[len(home):] if (folder + '/').startswith(home + '/') else folder
        words = f'! enter runs it in {where} · your next message takes it along'
        return f' {TEAL}{fit(words, w - 2)}{RESET}'
