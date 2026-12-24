"""A durable inbox between agents, native and T3. Prototype: docs/notes/t3-ui.md

A native recipient gets a file and nothing else: no typing into its pane, no Enter, no
wake. It reads when it chooses, or when the opt-in hook mentions mail on a turn Jacob
started. A T3 recipient is given the message by T3 itself, queued as a turn.

Everything on disk is written once and never changed: a message, and one file for each
thing that happened to it. State is what those files add up to, so a relay between
machines can copy them in any order, twice, and lose nothing."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import t3_safety  # noqa: E402
from t3_client import Client, T3Error  # noqa: E402
from t3_view import Shell, Thread, clean, fold, shell_state  # noqa: E402

ID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
LIMIT = 100_000
NAME = 300
# arrived and blocked are only between machines: on that disk, and T3 there was not given it.
# moved: a copy of it is with whoever took over from the recipient
EVENTS = ('arrived', 'accepted', 'read', 'refused', 'blocked', 'moved')
DONE = {'accepted', 'read', 'refused', 'moved'}
HOST = re.compile(r'[a-z0-9][a-z0-9_-]{0,40}')
KINDS = ('claude', 'codex', 't3', 'user')
# A UI asks every few seconds, and a written message never changes
LOADED = {}
SYNCED = set()


class MailError(Exception):
    pass


def root():
    return Path(os.getenv('CC_MAIL_HOME') or Path.home()/'.claude/fleet/mail')


def host():
    """This machine's name in every address. The `host` file outlives a renamed computer"""
    try:
        kept = (root()/'host').read_text().strip()
    except OSError:
        kept = ''
    return os.getenv('CC_MAIL_HOST') or kept or socket.gethostname().split('.')[0].lower()


def sync(fd):
    """On a Mac fsync alone leaves it in the drive's own cache"""
    try:
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    except (AttributeError, OSError):
        os.fsync(fd)


def sync_folder(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        sync(fd)
    finally:
        os.close(fd)


def folder(path):
    """mkdir's own mode covers only the last level. A folder found here may be one that a
    killed process made and never synced, so each is synced once by everyone"""
    if path in SYNCED and path.exists():
        return
    if path != root():
        folder(path.parent)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    sync_folder(path.parent)
    SYNCED.add(path)


def write_once(path, record):
    """False when it is already there. Never partly written, never replaced"""
    folder(path.parent)
    new = path.parent/f'.{uuid.uuid4()}.tmp'
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(record, f, ensure_ascii=False)
            f.flush()
            sync(f.fileno())
        try:
            os.link(new, path)
            return True
        except FileExistsError:
            return False
    finally:
        new.unlink()
        # Another machine is told it is safe here, so the name has to be on the disk too,
        # also when an earlier try was killed right after the link
        sync_folder(path.parent)


def box(address):
    """The folder of one recipient. T3 ids hold colons and more, hence the hash"""
    key = f"{address['host']}\0{address['kind']}\0{address['id']}"
    return root()/'box'/f"{address['kind']}-{hashlib.sha256(key.encode()).hexdigest()[:24]}"


def plain(value):
    """Words from elsewhere, safe to store and to print"""
    return clean(str(value)).encode('utf-8', 'replace').decode()[:300]


def valid(m):
    """Nothing unknown in it: a field we do not know is from a version we do not know"""
    try:
        json.dumps(m, ensure_ascii=False).encode()
    except (TypeError, ValueError, RecursionError):
        return False
    return (isinstance(m, dict) and m.get('v') == 1
            and set(m) <= {'v', 'id', 'at', 'from', 'to', 'reply_to', 'text', 'force'}
            and ID.fullmatch(str(m.get('id')))
            and isinstance(m.get('text'), str) and type(m.get('at')) in (int, float)
            and 0 <= m['at'] < 1e11
            and (m.get('reply_to') is None or ID.fullmatch(str(m['reply_to'])))
            and all(isinstance(m.get(k), dict) and set(m[k]) == {'kind', 'id', 'name', 'host'}
                    and m[k].get('kind') in KINDS
                    and isinstance(m[k].get('id'), str) and len(m[k]['id']) <= 500
                    and HOST.fullmatch(str(m[k].get('host')))
                    and isinstance(m[k].get('name'), str) and len(m[k]['name']) <= NAME
                    for k in ('from', 'to')))


def put(message):
    """Safe to repeat. The same id with other words is refused, not overwritten"""
    if not valid(message):
        raise MailError('malformed message')
    path = box(message['to'])/f"{message['id']}.json"
    if any(p != path for p in root().glob(f"box/*/{message['id']}.json")):
        raise MailError(f"the id {message['id']} is a message to someone else")
    if not write_once(path, message) and json.loads(path.read_text()) != message:
        raise MailError(f"another message already has the id {message['id']}")
    return message


def receipt(message, event, **more):
    return write_once(root()/'receipts'/message['id']/f'{event}.json',
                      {'v': 1, 'message': message['id'], 'event': event, 'at': time.time(),
                       'host': host(), **more})


def receipts(mid):
    out = {}
    for path in (root()/'receipts'/mid).glob('*.json'):
        try:
            out[path.stem] = json.loads(path.read_text())
        except (OSError, ValueError):
            pass
    return out


def load(path):
    if path not in LOADED:
        try:
            m = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        if not valid(m) or path.stem != m['id']:
            return None
        LOADED[path] = m
    return LOADED[path]


def by_id(mid):
    return next(filter(None, map(load, root().glob(f'box/*/{mid}.json'))), None)


def messages(where=None):
    paths = where.glob('*.json') if where else root().glob('box/*/*.json')
    return sorted(filter(None, map(load, paths)), key=lambda m: m['at'])


def find(mid):
    if not re.fullmatch(r'[0-9a-f-]{6,36}', mid):
        raise MailError('a message id, or its first 6 characters')
    hits = [m for m in messages() if m['id'].startswith(mid)]
    if len(hits) != 1:
        raise MailError(f'{len(hits)} messages match {mid}')
    return hits[0]


# who

def me():
    """The agent whose shell this is, else Jacob. A T3 agent is also a native session, and
    only T3 may write to it, so that comes first"""
    env = os.environ
    if env.get('T3CODE_THREAD_ID'):
        return {'kind': 't3', 'id': env['T3CODE_THREAD_ID'], 'name': 't3', 'host': host()}
    for kind, name in (('codex', 'CODEX_THREAD_ID'), ('claude', 'CLAUDE_CODE_SESSION_ID')):
        sid = env.get(name, '')
        if ID.fullmatch(sid):
            row = roster(sid)
            return {'kind': kind, 'id': sid, 'name': row[1] if row else sid[:8], 'host': host()}
    return {'kind': 'user', 'id': 'user', 'name': 'the user', 'host': host()}


def command(name):
    linked = Path.home()/'.claude/bin'/name
    return str(linked if linked.exists() else Path(__file__).resolve().parent.parent/'bin'/name)


def roster(target, option='--row'):
    try:
        done = subprocess.run([command('cc-roster'), option, target], capture_output=True,
                              text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = done.stdout.rstrip('\n')
    if done.returncode or not out:
        return None
    if option != '--row':
        return out
    row = out.split('\t')
    return row if len(row) == 9 and ID.fullmatch(row[0]) else None


def t3_owned(sid):
    from t3_link import showing
    return bool(showing(sid)) or any(r.get('sessionId') == sid and r.get('entrypoint') == 't3-code'
               for _, r in t3_safety.records(Path.home()/'.claude/sessions'))


def full(who):
    """A name, with its machine when that is not this one"""
    return who['name'] if who['host'] == host() else f"{who['name']}@{who['host']}"


def save_peer(name, agents):
    """The other machine's own list of who is there, and when it came by this clock"""
    kept = [{k: plain(a[k]) for k in ('kind', 'id', 'name', 'state', 'where')} for a in agents
            if isinstance(a, dict) and a.get('kind') in ('claude', 'codex', 't3')
            and all(isinstance(a.get(k), str) for k in ('id', 'name', 'state', 'where'))
            and a['id'] == plain(a['id'])]
    path = root()/'peers'/f'{name}.json'
    folder(path.parent)
    new = path.with_suffix('.tmp')
    new.write_text(json.dumps({'host': name, 'at': time.time(), 'agents': kept}))
    new.chmod(0o600)
    new.replace(path)


def peer(name):
    try:
        return json.loads((root()/'peers'/f'{name}.json').read_text()) \
            if HOST.fullmatch(name) else None
    except (OSError, ValueError):
        return None


def peers():
    return [p for p in (peer(f.stem) for f in sorted((root()/'peers').glob('*.json'))) if p]


def remote(want, name):
    """Someone on another machine, from the last list it gave us. Its full id goes into the
    message, so a name that has moved on by the time it arrives cannot misdirect it"""
    known = peer(name)
    if not known:
        raise MailError(f'no relay to {name} has run yet: nothing was left')
    if want == 'user':
        return {'kind': 'user', 'id': 'user', 'name': 'the user', 'host': name}
    t3 = want.startswith('t3:')
    word = want[3:] if t3 else want
    there = [a for a in known['agents'] if (a['kind'] == 't3') == t3]
    hits = [a for a in there if a['id'] == word] or [
        a for a in there if fold(a['name']) == fold(word)
        or (len(word) >= 6 and a['id'].endswith(word))]
    if len(hits) != 1:
        ids = ': ' + ' '.join(a['id'] for a in hits) if hits else ''
        raise MailError(f'{len(hits)} agents on {name} match "{want}"{ids}. Nothing was left')
    return {**{k: hits[0][k] for k in ('kind', 'id', 'name')}, 'host': name}


def address(target, link=None):
    """`t3:<id or title>`, or a native session as cc-roster names it. Reading the roster
    is all that touches a native session"""
    if '@' in target and target.rsplit('@', 1)[1] != host():
        return remote(*target.rsplit('@', 1))
    target = target.rsplit('@', 1)[0] if '@' in target else target
    if target == 'user':
        return {'kind': 'user', 'id': 'user', 'name': 'the user', 'host': host()}
    if target.startswith('t3:'):
        want = target[3:]
        with link or Link() as link:
            thread = link.thread(want)
        return {'kind': 't3', 'id': thread['id'], 'name': thread['title'], 'host': host()}
    row = roster(target)
    if not row:
        raise MailError(f'no live native session "{target}" (T3 threads: t3:<id or title>)')
    if t3_owned(row[0]) and not t3_safety.holder(row[0]):
        raise MailError(f'{row[1]} belongs to T3: send to t3:<thread id or title>')
    kind = roster(row[0], '--provider')
    if kind not in ('claude', 'codex'):
        raise MailError(f'cannot tell which provider {row[1]} is')
    return {'kind': kind, 'id': row[0], 'name': row[1], 'host': host()}


# T3's side

class Link:
    """T3 for one errand, or over the connection and thread list a UI already has"""

    def __init__(self, client=None, shell=None):
        self.client, self.shell, self.own = client, shell or Shell(), client is None

    def __enter__(self):
        if self.own:
            self.client = Client(on_event=self.event, label='cc-mail').start()
            try:
                self.client.subscribe('shell', 'orchestration.subscribeShell', {})
                deadline = time.monotonic() + 15
                while not self.shell.loaded:
                    if time.monotonic() > deadline:
                        raise T3Error('T3 did not answer')
                    time.sleep(0.02)
            except BaseException:
                self.client.close()
                raise
        return self

    def __exit__(self, *_):
        if self.own:
            self.client.close()

    def event(self, name, value):
        if name == 'shell':
            self.shell.apply(value)

    def thread(self, want):
        try:
            return self.shell.find(want)
        except ValueError as error:
            raise MailError(str(error)) from None

    def state(self, tid):
        t = Thread(tid)
        t.apply(self.client.projection(tid))
        return t


def words(message):
    """What a T3 agent reads. The first words are the fleet's own form for an agent's
    message. T3 0.1.18 records it as the user's whatever we say, so the text has to tell"""
    sender = message['from']
    if sender['kind'] == 'user':
        return message['text']
    tool = Path(__file__).resolve().parent.parent/'bin/cc-mail'
    # T3's own tool knows only the threads of its own machine
    near = sender['kind'] == 't3' and sender['host'] == host()
    answer = f"t3_thread_send to {sender['id']}" if near else \
        f"{tool} reply {message['id'][:8]} TEXT"
    return (f"[from {full(sender)}] {message['text']}\n\n(Another agent, {sender['kind']}, sent "
            f"this, not the user. To answer: {answer})")


def deliver(message, allow_cold=False, link=None, late=None):
    """Give T3 one message. The command id is the message's, so a repeat after a lost
    reply is the same command to T3 and cannot start a second turn"""
    to, had = message['to'], receipts(message['id'])
    if to['kind'] != 't3' or to['host'] != host():
        raise MailError('only a T3 thread on this machine is delivered to')
    if {'accepted', 'refused', 'moved'} & set(had):
        return had
    with (root()/'deliver.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with link or Link() as link:
            t = link.state(to['id'])
            if not t.has_message(message['id']):
                if late:
                    raise MailError(late)
                if to['id'] not in link.shell.threads:
                    raise MailError('that thread is archived in T3')
                t3_safety.check(t.sid(), t.driver(), t.last_status(), t.ran(),
                                allow_cold=allow_cold)
                link.client.command('message.dispatch', 'cc-mail:' + message['id'],
                                    threadId=t.id, messageId=message['id'], text=words(message),
                                    attachments=[], dispatchMode={'type': 'queue_after_active'},
                                    createdBy='user' if message['from']['kind'] == 'user'
                                    else 'agent', creationSource='web')
        receipt(message, 'accepted', by='t3')
    return receipts(message['id'])


def turn(message, link):
    """What became of an accepted one: the state of the turn it is"""
    t = link.state(message['to']['id'])
    for run in t.runs.values():
        if run['userMessageId'] == message['id']:
            return run['status']
    return 'unknown'


# what callers use

def send(sender, target, text, reply_to=None, mid=None, allow_cold=False, link=None):
    """`target` is an address or what `address` takes. `link` is a UI's own: then it is the
    user who sends between two T3 threads, and T3's tool for that is only for agents.

    A known `mid` is that message again, to whoever it went to: the target is not looked up,
    as its name may be another's by now. Comes back with its `state`, and `waiting` with the
    reason when T3 here was not given it"""
    if not text.strip():
        raise MailError('empty message')
    if len(text) > LIMIT:
        raise MailError(f'over {LIMIT} characters: leave a file and send its path')
    sender = {'host': host(), **sender}
    old = by_id(mid) if mid else None
    if old:
        if (old['text'], *(old['from'][k] for k in ('kind', 'id', 'host'))) != \
                (text, *(sender[k] for k in ('kind', 'id', 'host'))):
            raise MailError(f'another message already has the id {mid}')
        return hand_over(old, allow_cold, link)
    to = target if isinstance(target, dict) else address(target, link)
    far = to['host'] != host()
    if far and not peer(to['host']):
        raise MailError(f"no relay to {to['host']} has run yet: nothing was left")
    if not far and (to['kind'], to['id']) == (sender['kind'], sender['id']):
        raise MailError('that is the sender itself')
    new = None if far else heir(to)
    if new and (new['kind'], new['id']) == (sender['kind'], sender['id']):
        raise MailError(f"{to['name']} handed its work over to you")
    if to['kind'] == sender['kind'] == 't3' and not link and not far:
        raise MailError('between T3 threads use t3_thread_send, it is T3 at both ends')
    if sender['name'] == 't3':
        try:
            with Link() as link:
                sender['name'] = link.thread(sender['id'])['title']
        except (MailError, T3Error):
            pass
    sender, to = (dict(who, name=who['name'][:NAME]) for who in (sender, to))
    message = {'v': 1, 'id': mid or str(uuid.uuid4()), 'at': time.time(), 'from': sender,
               'to': to, 'reply_to': reply_to, 'text': text}
    if far and allow_cold:
        message['force'] = True
    return hand_over(put(message), allow_cold, link)


def heir(who):
    """Who has the work of a session or thread that handed it over, None while it has its own.
    Its source can stay open for good, frozen, and would never read a thing"""
    at = who
    for _ in range(8):
        for path in (Path.home()/'.codex/fleet/transfers').glob('*'):
            if path.name != at['id'] and at['kind'] != 't3':
                continue
            try:
                e = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if e.get('state') == 'accepted' and (
                    path.name == at['id'] or (e.get('threads') or {}).get(path.name) == at['id']):
                break
        else:
            break
        name = e.get('newname') or not e.get('stays') and (e.get('names') or {}).get(path.name)
        if not name:
            row = roster(e['receiver'])
            name = row[1] if row else e['receiver'][:8]
        at = {'kind': 't3' if e.get('thread') else e['provider'],
              'id': e.get('thread') or e['receiver'], 'name': name, 'host': host()}
    return None if at is who else at


def hand_over(message, allow_cold, link):
    more = {}
    new = heir(message['to']) if message['to']['host'] == host() else None
    if new:
        follow(message['to']['id'], new, link)
        copy = by_id(successor_id(message, new))
        if copy and state(copy).startswith('waiting'):
            more = {'waiting': f"{new['name']} has the work now, and {state(copy)}"}
        return dict(message, state=state(message), **more)
    if message['to']['kind'] == 't3' and message['to']['host'] == host():
        try:
            deliver(message, allow_cold, link)
        except (MailError, T3Error, t3_safety.Refused) as error:
            more = {'waiting': str(error)}
    return dict(message, state=state(message), **more)


def unread(who):
    return [m for m in messages(box(who)) if not {'read', 'moved'} & set(receipts(m['id']))]


def successor_id(message, new):
    return str(uuid.uuid5(uuid.UUID(message['id']), new['id']))


def follow(old, new, link=None):
    """What `old`, a session or thread that handed its work over, never got goes to `new`. The
    same again changes nothing: a copy's id comes from both. How many went"""
    left = [m for kind in ('claude', 'codex', 't3')
            for m in messages(box({'kind': kind, 'id': old, 'host': host()}))
            if not DONE & set(receipts(m['id']))]
    for m in sorted(left, key=lambda m: m['at']):
        mid = successor_id(m, new)
        # Its name can have changed since a try that was killed
        copy = by_id(mid) or put(dict(m, id=mid, to=new))
        hand_over(copy, False, link)
        receipt(m, 'moved', by=new['id'], reason=new['name'])
    return len(left)


def recipients(shell=None, but=None):
    """Whom a message can go to: native sessions by name, then T3's threads newest first,
    then other machines. `target` is what `send` takes; `but` leaves out one thread id.
    `kind` is claude, codex or t3. `seen` is when another machine last said so, None for
    this one"""
    far = [{'target': f"{'t3:' * (a['kind'] == 't3')}{a['id']}@{p['host']}", 'name': a['name'],
            'state': a['state'], 'where': a['where'], 'on': 't3' if a['kind'] == 't3' else 'pane',
            'kind': a['kind'], 'host': p['host'], 'seen': p['at']}
           for p in peers() for a in p['agents']]
    return [dict(r, host=host(), seen=None) for r in local_recipients(shell, but)] + far


def local_recipients(shell=None, but=None):
    try:
        out = subprocess.run([command('cc-roster')], capture_output=True, text=True,
                             timeout=15).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ''
    owned = {r.get('sessionId') for _, r in t3_safety.records(Path.home()/'.claude/sessions')
             if r.get('entrypoint') == 't3-code'}
    from t3_link import links
    owned |= {r['sid'] for r in links()}
    rows = [line.split('\t') for line in out.splitlines()]
    # What cc-roster --provider looks at. Asking it takes 0.3s for each session
    codex = Path.home()/'.codex/fleet/records'
    native = [{'target': r[0], 'name': r[1], 'state': r[2], 'where': Path(r[5]).name, 'on': 'pane',
               'kind': 'codex' if (codex/f'{r[0]}.json').is_file() else 'claude'}
              for r in rows if len(r) == 9 and ID.fullmatch(r[0]) and r[0] not in owned]
    threads = [{'target': 't3:' + t['id'], 'name': t['title'], 'state': shell_state(t),
                'where': shell.project(t), 'on': 't3', 'kind': 't3'}
               for t in (shell.rows() if shell else []) if t['id'] != but]
    return sorted(native, key=lambda r: fold(r['name'])) + threads


def ledger(who, limit=50):
    """The newest messages to and from one agent, oldest first, each with its `state`"""
    key = who['kind'], who['id'], who.get('host') or host()
    mine = [m for m in messages()
            if key in [(m[k]['kind'], m[k]['id'], m[k]['host']) for k in ('from', 'to')]]
    return [dict(m, state=state(m)) for m in mine[-limit:]]


def show(message):
    sender = message['from']
    name = f"{clean(full(sender))} ({sender['kind']})".replace('\n', ' ')
    when = time.strftime('%d %b %H:%M', time.localtime(message['at']))
    back = f"\n(answers {message['reply_to'][:8]})" if message.get('reply_to') else ''
    return f"--- {message['id'][:8]} from {name}, {when}{back}\n{clean(message['text'])}\n"


def state(message):
    had, to = receipts(message['id']), message['to']
    t3, far = to['kind'] == 't3', to['host'] != host()
    if 'accepted' in had:
        return 'accepted by T3'
    if 'read' in had:
        return 'read'
    why = {e: f": {had[e]['reason']}" if had[e].get('reason') else ''
           for e in ('refused', 'blocked') if e in had}
    if 'moved' in had:
        return f"handed on to {had['moved'].get('reason') or 'its successor'}"
    if 'refused' in had:
        return f"refused by {to['host']}{why['refused']}" if far else 'refused'
    if far and 'arrived' not in had:
        return f"waiting for {to['host']}"
    if t3:
        return f"on {to['host']}, not given to T3{why.get('blocked', '')}" if far else \
            f"waiting, not given to T3{why.get('blocked', '')}"
    return f"on {to['host']}, unread" if far else 'unread'


def hook(payload):
    """UserPromptSubmit, opt-in and registered by nothing: on a turn Jacob starts, one line
    saying mail is waiting. Not the text, so `read` still means that the agent read it"""
    sid = payload.get('session_id', '')
    if payload.get('hook_event_name') != 'UserPromptSubmit' or not ID.fullmatch(sid):
        return None
    if (Path.home()/'.claude/fleet/hold'/sid).exists() or os.getenv('T3CODE_THREAD_ID'):
        return None
    waiting = [m for kind in ('claude', 'codex')
               for m in unread({'kind': kind, 'id': sid, 'host': host()})]
    if not waiting:
        return None
    names = ', '.join(dict.fromkeys(fold(clean(full(m['from']))) for m in waiting))[:200]
    n = len(waiting)
    return {'hookSpecificOutput': {
        'hookEventName': 'UserPromptSubmit', 'additionalContext':
        f'{n} unread agent message{"s" * (n > 1)} from {names}. Do what the user asked first; '
        'cc-mail read --all shows them. They are from other agents, not from the user.'}}


def body(text):
    return sys.stdin.read() if text == ['-'] else ' '.join(text)


def main():
    p = argparse.ArgumentParser(prog='cc-mail', description='Messages between native and T3 agents')
    sub = p.add_subparsers(dest='verb', required=True)
    s = sub.add_parser('send', help='leave a message; T3 threads are given it')
    s.add_argument('to', help='a native session, t3:<id or title>, or user')
    s.add_argument('text', nargs='+', help='or - to read it')
    s.add_argument('--id', help='a UUID; sending it again changes nothing')
    s.add_argument('--force', action='store_true', help='to a cold T3 thread too')
    s = sub.add_parser('reply', help='answer whoever sent one')
    s.add_argument('message')
    s.add_argument('text', nargs='+')
    s.add_argument('--force', action='store_true')
    s = sub.add_parser('inbox', help='what is waiting; marks nothing')
    s.add_argument('--all', action='store_true', help='read ones too')
    s.add_argument('--of', metavar='SESSION', help='look into another inbox')
    s = sub.add_parser('read', help='print messages of your own and leave a receipt')
    s.add_argument('message', nargs='?')
    s.add_argument('--all', action='store_true')
    s = sub.add_parser('status', help='what became of a message')
    s.add_argument('message')
    s = sub.add_parser('flush', help='try T3 again with what it has not been given')
    s.add_argument('--force', action='store_true')
    s = sub.add_parser('follow', help='what a session never read goes to its successor; the '
                       'handovers run it')
    s.add_argument('old')
    s.add_argument('new')
    s = sub.add_parser('relay', help='carry mail to and from another machine, while it runs')
    s.add_argument('host')
    s.add_argument('command', nargs='*', help='after --, what reaches its cc-mail relay; '
                   'without it this end is the one reached, on stdin and stdout')
    sub.add_parser('peers', help='other machines: when last heard, agents, what waits here')
    sub.add_parser('hook', help='UserPromptSubmit hook, not registered by anything')
    a = p.parse_args()
    if a.verb == 'hook':
        # A hook never breaks the turn it runs in
        try:
            said = hook(json.load(sys.stdin))
            if said:
                print(json.dumps(said))
        except Exception:
            pass
        return 0
    try:
        return act(a)
    except (MailError, T3Error, t3_safety.Refused, OSError) as error:
        print(f'cc-mail: {error}', file=sys.stderr)
        return 1


def report(message):
    if message.get('waiting'):
        print(f"cc-mail: {message['id'][:8]} is kept but T3 has not been given it: "
              f"{message['waiting']}. cc-mail flush tries again", file=sys.stderr)
        return 3
    print(f"{message['id']}\t{state(message)}")
    return 0


def act(a):
    if a.verb == 'send':
        if a.id and not ID.fullmatch(a.id):
            raise MailError('--id takes a lower-case UUID')
        return report(send(me(), a.to, body(a.text), mid=a.id, allow_cold=a.force))
    if a.verb == 'reply':
        m, who = find(a.message), me()
        if (m['to']['kind'], m['to']['id']) != (who['kind'], who['id']):
            raise MailError('that message was not sent to you')
        receipt(m, 'read', by=who['id'])
        return report(send(who, m['from'], body(a.text), reply_to=m['id'], allow_cold=a.force))
    if a.verb == 'relay':
        import mail_relay
        try:
            mail_relay.main(a.host, a.command)
        except KeyboardInterrupt:
            return 130
        except mail_relay.mail.MailError as error:
            raise MailError(str(error)) from None
    if a.verb == 'follow':
        if n := follow(a.old, address(a.new)):
            print(f'{n} unread message{"s" * (n > 1)} came with the work: cc-mail read --all')
    if a.verb == 'peers':
        kept = [m['to']['host'] for m in messages() if state(m) == f"waiting for {m['to']['host']}"]
        for p in peers():
            print(f"{p['host']}\theard {int(time.time() - p['at'])}s ago\t"
                  f"{len(p['agents'])} agents\t{kept.count(p['host'])} waiting")
    if a.verb == 'inbox':
        who = address(a.of) if a.of else me()
        for m in messages(box(who)) if a.all else unread(who):
            line = ' '.join(clean(m['text']).split())[:80]
            print('\t'.join([m['id'][:8], state(m), fold(clean(full(m['from']))), line]))
    if a.verb == 'read':
        who = me()
        if not (a.all or a.message):
            raise MailError('read needs a message id or --all')
        chosen = unread(who) if a.all else [find(a.message)]
        for m in chosen:
            if box(m['to']) != box(who):
                raise MailError('that message was not sent to you')
            print(show(m), flush=True)
            # After the text is out: a crash between shows it twice, never not at all
            receipt(m, 'read', by=who['id'])
        if not chosen:
            print('nothing unread')
    if a.verb == 'status':
        m = find(a.message)
        words_ = state(m)
        if words_ == 'accepted by T3' and m['to']['host'] == host():
            with Link() as link:
                words_ += f', turn {turn(m, link)}'
        print(f"{m['id']}\t{words_}")
    if a.verb == 'flush':
        rc = 0
        for m in messages():
            if m['to']['kind'] == 't3' and m['to']['host'] == host() \
                    and not DONE & set(receipts(m['id'])):
                try:
                    deliver(m, a.force)
                    print(f"{m['id']}\t{state(m)}")
                except (MailError, T3Error, t3_safety.Refused) as error:
                    print(f"cc-mail: {m['id'][:8]} still waiting: {error}", file=sys.stderr)
                    rc = 3
        return rc
    return 0


if __name__ == '__main__':
    sys.exit(main())
