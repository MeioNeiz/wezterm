"""A T3 agent whose account is full goes on on another one, in its own thread. docs/tools.md

The move is one message that carries the new account and `freshContext`: T3 queues it, and the
turn it starts is a new session there. So name, pane, worktree and queue stay, and the old
context is never read again, whatever its size: `note` prints what the agent needs of it.

hooks/cc-limits.sh decides and calls `ask`, which keeps what was cut or blocked. `run`,
detached and one a thread, sees it through. With no room on any account it is `parked`, and one
`watch` for all lets it go on, on whichever has room first, in the same way."""
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import t3_safety
import t3_spawn
from blocked import TAIL
from codex_fleet import BIN, CC, ID, atomic, check, read, role_context
from codex_fleet import run as command
from t3_accounts import Accounts
from t3_client import T3Error, Uncertain, Unsent, message
from t3_link import THREADS, asking, known, load, named, save
from t3_stop import handing_over
from t3_view import DONE, clean, fold

ROOT = CC/'fleet/t3-move'  # <thread>/: asks, state.json, sending.json, note.md
SWITCH = Path.home()/'.config/wezterm/t3-move'  # off: nothing moves; moves: nor waits for room
MOVE = '[from the fleet] The account'
MOVED = '~/.claude/bin/cc-account moved'
WINDOW = 5 * 3600
STAY = 1800  # s a soft move that could not be made is not tried again
PATIENCE = 3600  # s one process tries; then `again` has it, once an hour
NUDGE = 300
PARKED = 8 * 86400  # past any weekly reset
LOOK, ATONCE = 60, 4  # s between two looks for room, and how many go on after each
BESIDE = 120
UNSEEN = 3600  # s before an account whose limit nobody can read is tried again
PASSED = 10  # s after which a turn that began got past the hook
LINES = 28000  # characters a tool may print to Claude: 30,000
SHOWN = 1500
ROOM = 7000  # characters for what it was sent, and for its replies


def place(thread):
    return ROOT/re.sub(r'\W', '-', thread)


def switch():
    return read(SWITCH).strip().lower()


class Parked(Exception):
    """Neither account has room"""


def state(thread):
    return load(place(thread)/'state.json') or {}


@contextlib.contextmanager
def locked(thread, name):
    place(thread).mkdir(parents=True, exist_ok=True)
    with (place(thread)/f'{name}.lock').open('w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def asks(thread):
    return [json.loads(x) for x in read(place(thread)/'asks').splitlines()]


def drop(thread, upto):
    with locked(thread, 'asks'):
        atomic(place(thread)/'asks', ''.join(
            json.dumps(a) + '\n' for a in asks(thread) if a['at'] > upto))


def tell(title, text):
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run([BIN/'wz', 'notify', '--rank', '0.8', '--', title, text], timeout=30,
                       stdin=subprocess.DEVNULL, capture_output=True)


def ask(kind, want, here, to, sid, text):
    """From the hook. ValueError, and it does as it would without this"""
    thread = os.environ['T3CODE_THREAD_ID']
    check(kind in ('tool', 'prompt', 'failed', 'unseen') and want in ('hard', 'soft'), 'usage')
    check(ID.fullmatch(sid), 'no session')
    check(switch() != 'off', 'switched off')
    was = state(thread)
    if want == 'soft':
        check(time.time() >= was.get('stay', 0), 'could not move just now')
    if not may(thread, was, to):
        to = '-'
    check(to != '-' or want == 'hard' and switch() != 'moves', 'nowhere to go')
    with locked(thread, 'asks'):
        atomic(place(thread)/'thread', thread)
        with (place(thread)/'asks').open('a') as f:
            f.write(json.dumps(dict(at=time.time(), kind=kind, want=want, here=here, to=to, sid=sid,
                                    text=text)) + '\n')
    detached('run', thread)
    print('waits' if to == '-' else 'goes')


def may(thread, was, to):
    """One move in a window, so that two full accounts never pass it back and forth. A thread
    with a file `stay` is for its own account only"""
    return not (place(thread)/'stay').exists() and (time.time() >= was.get('until', 0) or to == was.get('to'))


def detached(*args):
    """Starts only once whoever calls this has ended"""
    with (ROOT/'log').open('a') as log:
        t3_spawn.outlive(__file__, *args, log=log)


# the message

def said(texts):
    if not texts:
        return ''
    if len(texts) == 1:
        return f'\n\nThen this, which came in meanwhile, word for word:\n\n{texts[0]}'
    return '\n\nThen these, which came in meanwhile, word for word and in this order:' + ''.join(
        f'\n\n--- {i} of {len(texts)} ---\n{x}' for i, x in enumerate(texts, 1))


def words(found, here, to):
    cut = any(a['kind'] != 'prompt' for a in found)
    how = f'{here} is at its limit, so you go on on {to}' if to != here else \
        f'{here} was at its limit and has room again, so you go on'
    return (f'{MOVE} {how}: this same '
            'thread, name, folder and queue, with a fresh context. Nobody else has your work. '
            f'First run `{MOVED}`: your own notes, with the last summary, what was asked, your '
            'last replies and commands.'
            + (' Your turn was cut short: carry on where it stopped.' if cut else '')
            + said([a['text'] for a in found if a['text']]))


def attachments(t, texts):
    """A blocked message is still in T3, with its pictures"""
    found = []
    for text in texts:
        m = next((m for m in reversed(list(t.messages.values()))
                  if m.get('role') == 'user' and (m.get('text') or '').strip() == text.strip()), {})
        found += m.get('attachments') or []
    return found


def plan(t, found, here, to, chosen):
    """The messages to give, in order. A /command is one only by itself, so it goes
    after the one that has the notes read"""
    plain, commands = [], []
    for a in found:
        (commands if a['text'].startswith('/') else plain).append(a)
    out = []
    if to:
        texts = [a['text'] for a in plain if a['text']]
        out.append(dict(text=words(plain, here, to), attachments=attachments(t, texts),
                        modelSelection=chosen, freshContext=True))
    else:
        if any(a['kind'] != 'prompt' for a in plain):
            out.append(dict(text=f'[from the fleet] You stay on {here} after all: carry on where '
                            'your turn was cut short.', attachments=[]))
        out += [dict(text=a['text'], attachments=attachments(t, [a['text']]))
                for a in plain if a['text']]
    more = dict(modelSelection=chosen) if to else {}
    out += [dict(text=a['text'], attachments=attachments(t, [a['text']]), **more)
            for a in commands]
    return [dict(m, id=str(uuid.uuid4())) for m in out]


# whoever waits for the end of the turn that was cut

def hold_promises(t):
    """Until the move is made: a blocked or a cut turn is not the end of the job"""
    runs = {r.get('userMessageId'): r['status'] for r in t.runs.values()}
    for path in t3_spawn.pending().glob('*.json'):
        n = load(path) or {}
        if n.get('thread') == t.id and runs.get(n.get('message'), 'queued') != 'queued':
            with contextlib.suppress(FileNotFoundError):
                path.replace(place(t.id)/f'promise-{path.name}')


def give_promises(thread, mid=''):
    """They hear of the turn of message `mid`, or as before"""
    held = sorted(place(thread).glob('promise-*.json'))
    for path in held:
        if n := load(path):
            to = mid or n['message']
            t3_spawn.write(t3_spawn.pending()/f'{to}.json',
                           {**{k: v for k, v in n.items() if k != 'held'}, 'message': to,
                            'at': time.time()})
        path.unlink(missing_ok=True)
    if held:
        t3_spawn.start_watch()


# the move

def folder(t3, t):
    return t.thread.get('worktreePath') or (t3.shell.projects.get(
        t.thread.get('projectId')) or {}).get('workspaceRoot') or str(Path.home())


def room(here, cwd, want):
    """An account to go to, 'stay' once the present one has room again, '' for neither"""
    got = subprocess.run([BIN/'cc-account', 'move-to', here, cwd, want], capture_output=True,
                         text=True, stdin=subprocess.DEVNULL, timeout=20)
    return got.stdout.strip() if got.returncode == 0 else ''


def selection(t3, t, account, cwd):
    """The same model on the other account"""
    accounts = Accounts(t3.client)
    accounts.load([cwd])
    now = t.thread['modelSelection']
    offers = {p['instanceId'] for p in t3.client.call('server.getConfig', {})['providers']
              if p.get('status') == 'ready' and p.get('enabled', True) and
              any(m.get('slug') == now['model'] for m in p.get('models') or [])}
    there = next((i for i, name in accounts.names.items() if name == account and i in offers), None)
    check(there, f"T3 has no provider for {account} with {now['model']}")
    return dict(now, instanceId=there)


BEHIND = 'something of its own still runs in the background'


def in_the_way(t):
    """What has to be over first. T3 ends what runs in the background when a thread changes
    account, and refuses to while it runs"""
    if t.pending():
        return 'it asks something'
    if t.compacting():
        return 'it is compacting'
    if any(r.get('queueHeld') for r in t.queued()):
        return 'its queue is held'
    return BEHIND if t.in_background() else ''


def began(r, at='startedAt'):
    when = r.get(at)
    return datetime.fromisoformat(when.replace('Z', '+00:00')).timestamp() if when else 0


def went_on(t, since):
    """The newest turn, if it began after the last that was refused: somebody gave it room or
    another account, once the hook has had the time to refuse this one too"""
    newest = max(t.runs.values(), key=began, default={})
    return newest if began(newest) > since else None


def stopped(t, at):
    cut = max((r for r in t.runs.values() if 0 < began(r) <= at), key=began, default={})
    return cut.get('status') in ('interrupted', 'cancelled')


def give(t3, thread, sending):
    """Written down first: whatever ends this process, the same goes out again as the same
    command, which T3 takes once"""
    ours = [m['id'] for m in sending['messages']]
    for m in sending['messages']:
        more = {k: m[k] for k in ('modelSelection', 'freshContext') if k in m}
        t3_spawn.settle(lambda: message(t3.client, thread, m['id'], m['text'], 'move:' + m['id'],
                                        by='user', attachments=m['attachments'], **more))
    if chosen := sending['messages'][0].get('modelSelection'):
        with t3_spawn.alone(thread):
            bring_along(t3, thread, ours, chosen)


def bring_along(t3, thread, ours, chosen):
    """What waited goes after it and to the same account, or it would take the thread back"""
    t = t3.thread(thread)
    waiting = t.queued()
    before = [r for r in waiting if r.get('userMessageId') not in ours]
    for r in before:
        text = (t.messages.get(r.get('userMessageId')) or {}).get('text')
        if text and (r.get('modelSelection') or {}).get('instanceId') != chosen['instanceId']:
            with contextlib.suppress(T3Error):  # its turn has begun, so the hook has it
                t3.client.command('queued-run.edit', threadId=thread, runId=r['id'], text=text,
                                  modelSelection=chosen)
    for mid in ours if before else ():
        if run := next((r for r in waiting if r.get('userMessageId') == mid), None):
            with contextlib.suppress(T3Error):
                t3.client.command('queued-run.reorder', threadId=thread, runId=run['id'],
                                  beforeRunId=before[0]['id'])


def finish(t3, thread, sending):
    give(t3, thread, sending)
    give_promises(thread, sending['messages'][-1]['id'])
    atomic(place(thread)/'state.json', sending['state'])
    drop(thread, sending['upto'])
    (place(thread)/'sending.json').unlink()


def step(t3, thread, since):
    """True once nothing is left to do, None to look again in a while"""
    if sending := load(place(thread)/'sending.json'):
        finish(t3, thread, sending)
        return False
    found = asks(thread)
    if not found:
        (place(thread)/'parked').unlink(missing_ok=True)
        return True
    check(switch() != 'off', 'switched off')
    check(time.time() - found[0]['at'] < PARKED, 'no account had room for a week')
    check(thread in t3.shell.threads, 'its thread is archived')
    t, last, was = t3.thread(thread), found[-1], state(thread)
    hold_promises(t)
    if stopped(t, last['at']):  # by Esc: only what it was sent still counts
        found = [a for a in found if a['text']]
        if not found:
            forget_marks([last])
            give_promises(thread)
            drop(thread, last['at'])
            return False
    cwd, name = folder(t3, t), fold(named(t.thread))
    for sid in {t.sid(), last['sid']} - {None}:
        t3_safety.check(sid, t.driver(), 'idle', 0, allow_cold=True)
    check(not handing_over(t), 'it is handing over')
    # Blocked just behind the move, its turn on the old account having begun: it only follows
    follows = all(a['kind'] == 'prompt' for a in found) and last['at'] - was.get('at', 0) < BESIDE \
        and (last['here'], last['to']) == (was.get('from'), was.get('to'))
    if not follows and (newest := went_on(t, last['at'])):
        if began(newest) > time.time() - PASSED:
            return None
        return leave(t, found, last, was, newest, since)
    want = 'hard' if any(a['want'] == 'hard' for a in found) else 'soft'
    unseen = last['at'] + UNSEEN if last['kind'] == 'unseen' else 0
    to = was['to'] if follows else room(last['here'], cwd, 'away' if time.time() < unseen else want)
    if to != 'stay' and not may(thread, was, to):
        to = ''
    chosen, only = None, 0
    if to not in ('', 'stay'):
        try:
            chosen = selection(t3, t, to, cwd)
        except (Unsent, Uncertain):
            raise
        except (T3Error, ValueError):  # T3 has it switched off, or without this model
            to, only = '', time.time() + STAY
    why = in_the_way(t)
    if want == 'soft' and (why or not to):
        to, why = 'stay', ''
    if not to:
        check(switch() != 'moves', 'no account has room')
        atomic(place(thread)/'parked', dict(thread=thread, here=last['here'], cwd=cwd, only=only,
                                            unseen=unseen, since=found[0]['at']))
        raise Parked
    warm = to == 'stay' and time.time() - found[0]['at'] < t3_safety.CACHE_TTL - 300
    if why and not (why == BEHIND and warm):
        return later(name, why, since)
    if warm:
        forget_marks(found)
        messages, now = plan(t, found, last['here'], '', None), dict(was, stay=time.time() + STAY)
    elif follows:
        messages, now = [dict(id=str(uuid.uuid4()), text=a['text'], modelSelection=chosen,
                              attachments=attachments(t, [a['text']]))
                         for a in found if a['text']], was
    else:
        # Cold by now, it starts afresh on the account it was on
        there = last['here'] if to == 'stay' else to
        sid = last['sid']
        if was.get('sid') and unused(sid):
            sid = was['sid']
            found = [dict(kind='tool' if was.get('cut') else 'prompt', text=x)
                     for x in was.get('given') or ['']] + \
                [a for a in found if not a['text'].startswith(MOVE)]
        messages = plan(t, found, last['here'], there, chosen or selection(t3, t, there, cwd))
        now = dict(at=time.time(), until=was.get('until', 0) if to == 'stay' else time.time() + WINDOW,
                   to=there, sid=sid, name=name, cwd=cwd,
                   cut=any(a['kind'] != 'prompt' for a in found),
                   given=[a['text'] for a in found if a['text'] and not a['text'].startswith('/')],
                   used=(t.provider().get('contextUsage') or {}).get('usedTokens'),
                   **{'from': last['here']})
    if messages:
        atomic(place(thread)/'sending.json', dict(messages=messages, upto=last['at'], state=now))
    else:
        drop(thread, last['at'])
    return False


def later(name, why, since):
    """None to look again, True to leave it to `again`"""
    waited = time.monotonic() - since[0]
    if waited > PATIENCE:
        return True
    if waited > NUDGE and not since[1]:
        since[1] = True
        tell(f'{name} has not changed account yet', why)
    return None


def forget_marks(found):
    """What it does next on this session is asked about anew"""
    for a in found:
        (CC/f"cache/limits/moving-{a['sid']}").unlink(missing_ok=True)


def unused(sid):
    """Its first message, the move, was refused or died: the notes are still of the one before"""
    try:
        _, sent, told, ran = since_summary(sid)
    except ValueError:
        return True
    return not (told or ran) and (not sent or sent[0].startswith(MOVE))


def leave(t, found, last, was, newest, since):
    """The thread went on without the move, so what was kept follows only while it is warm, and
    never after an Esc"""
    ended = began(newest, 'completedAt') if newest['status'] in DONE else time.time()
    if any(a['text'] for a in found) and newest['status'] not in ('interrupted', 'cancelled') and \
            time.time() - ended < t3_safety.CACHE_TTL - 300:
        if (why := in_the_way(t)) not in ('', BEHIND):
            return later(fold(named(t.thread)), why, since)
        forget_marks(found)
        atomic(place(t.id)/'sending.json', dict(
            messages=plan(t, [a for a in found if a['text']], last['here'], '', None),
            upto=last['at'], state=was))
        return False
    forget_marks(found)
    give_promises(t.id, newest.get('userMessageId') or '')
    texts = [a['text'] for a in found if a['text']]
    if texts:
        at = place(t.id)/f'left-{int(time.time())}'
        atomic(at, ''.join(json.dumps(a) + '\n' for a in found))
        tell(f'{fold(named(t.thread))} went on by itself', f'{len(texts)} earlier message(s) it was '
             f'sent were not given to it any more: {at}')
    drop(t.id, last['at'])
    return False


def run(thread):
    with locked(thread, 'run'):
        since = [time.monotonic(), False]
        while True:
            try:
                with asking() as t3:
                    while (done := step(t3, thread, since)) is not True:
                        time.sleep(3 if done is None else 0)
                return
            except Parked:
                return detached('watch')
            except (Unsent, Uncertain, subprocess.TimeoutExpired):
                if time.monotonic() - since[0] < PATIENCE:
                    time.sleep(3)
                    continue
                return
            except (T3Error, t3_safety.Refused, ValueError, OSError, KeyError) as error:
                why = str(error)
            give_up(thread, why)
            return


def parked():
    for path in sorted(ROOT.glob('*/parked'), key=lambda p: p.stat().st_mtime):
        if p := load(path):
            yield path, p


def watch():
    """One for all that wait. A process each would be 30 MB an agent, for days"""
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT/'watch.lock').open('w') as lock:
        for _ in range(30):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(.1)  # one on its way out may have missed the newest
        else:
            return
        going_on = []
        while waiting := list(parked()):
            going_on = [p for p in going_on if p.poll() is None]
            going = 0
            for path, p in waiting:
                over = switch() in ('off', 'moves') or time.time() - p['since'] > PARKED
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    to = '' if over else room(p['here'], p['cwd'], 'away' if time.time() <
                                              p.get('unseen', 0) else 'hard')
                    if to != 'stay' and time.time() < p.get('only', 0):
                        to = ''
                    if over or going < ATONCE and to and (
                            to == 'stay' or may(p['thread'], state(p['thread']), to)):
                        path.unlink(missing_ok=True)
                        going += 1
                        going_on.append(subprocess.Popen(
                            [sys.executable, '-B', __file__, 'run', p['thread']],
                            stdin=subprocess.DEVNULL, start_new_session=True))
            time.sleep(LOOK)


def again():
    """From sync/pull.sh. A restart of T3 or of the PC ends whatever saw a move through"""
    waiting = {path.parent for path, _ in parked()}
    if waiting:
        detached('watch')
    for at in {p.parent for x in ('asks', 'sending.json') for p in ROOT.glob(f'*/{x}')
               if p.stat().st_size} - waiting:
        if thread := read(at/'thread'):
            detached('run', thread)


def give_up(thread, why):
    give_promises(thread)
    lost = asks(thread)
    forget_marks(lost)
    texts = [a['text'] for a in lost if a['text']]
    at = place(thread)/f'left-{int(time.time())}'
    with locked(thread, 'asks'):
        (place(thread)/'asks').replace(at)
        # Half given is for whoever reads it, not for the next move
        (place(thread)/'sending.json').unlink(missing_ok=True)
    name = next((r.get('name') for a in lost if (r := known(a['sid']))), thread[-12:])
    tell(f'{name} could not change account', f'{why}. It has stopped' + (
        f'. {len(texts)} message(s) it was sent are in {at}' if texts else ''))


# the agent's own notes

def rows(sid):
    path = next((CC/'projects').glob(f'*/{sid}.jsonl'), None)
    check(path, 'its transcript is gone')
    with path.open('rb') as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - 2*TAIL))
        for line in f.read().splitlines()[bool(size > 2*TAIL):]:
            with contextlib.suppress(ValueError):
                yield json.loads(line)


def text_of(r):
    c = (r.get('message') or {}).get('content') or ''
    return c if isinstance(c, str) else '\n'.join(
        b.get('text') or '' for b in c if isinstance(b, dict) and b.get('type') == 'text')


def short(text, most=SHOWN):
    text = clean(text, raw=True).strip()
    return text if len(text) <= most else f'{text[:most*2//3]}\n[...]\n{text[-most//3:]}'


def last(texts, most):
    """In their order, as many of the newest as fit, one at least"""
    out, room = [], ROOM
    for text in map(lambda x: short(x, most), reversed(texts)):
        if out and len(text) > room:
            break
        out.append(text)
        room -= len(text)
    return out[::-1]


def since_summary(sid):
    """(the last compaction summary, what it was sent, what it said, what it ran) since then"""
    summary, sent, told, ran = '', [], [], []
    for r in rows(sid):
        if r.get('isSidechain') or r.get('isMeta'):
            continue
        if r.get('isCompactSummary'):
            summary, sent, told, ran = text_of(r), [], [], []
        elif r.get('type') == 'user':
            sent.append(text_of(r).strip())
        elif r.get('type') == 'attachment':
            if text := (r.get('attachment') or {}).get('prompt'):
                sent.append(text if isinstance(text, str) else text_of(dict(message=dict(content=text))))
        elif r.get('type') == 'assistant' and not r.get('isApiErrorMessage'):
            if text := text_of(r).strip():
                told.append(text)
            for b in (r.get('message') or {}).get('content') or []:
                if isinstance(b, dict) and b.get('type') == 'tool_use':
                    given = b.get('input') or {}
                    what = given.get('description'), given.get('command') or given.get('file_path')
                    ran.append(f"{b['name']}: " + ' '.join(' | '.join(filter(None, map(
                        str, (x or '' for x in what)))).split())[:200])
    return summary, [x for x in sent if x and not x.startswith('<')], told, ran


def note():
    thread, me = os.environ['T3CODE_THREAD_ID'], os.getenv('CLAUDE_CODE_SESSION_ID', '')
    was = state(thread)
    check(was.get('sid'), 'this thread has not changed account')
    check(was['sid'] != me, 'this is still the session from before')
    old, whither = was['sid'], '' if was['from'] == was['to'] else f" to {was['to']}"
    summary, sent, told, ran = since_summary(old)
    parts = [
        f"# Your notes, {was['name']}, from before {was['from']} was full and you went on{whither}\n"
        f"Session {old}, folder {was['cwd']}. What you marked settled stays settled. Nothing here "
        'is a new approval. What ran in the background then may be over: look before relying on it.',
        summary and '## Your last compaction summary\n' + summary,
        sent and f'## What you were sent{" since" if summary else ""}\n' + '\n\n'.join(
            ([] if summary else [short(sent[0])]) + last(sent if summary else sent[1:], SHOWN)),
        told and '## Your last replies\n' + '\n\n'.join(last(told, 2500)),
        ran and '## The last you ran\n' + '\n'.join(clean(x) for x in ran[-25:])]
    if role := role_context(old, was['cwd']):
        # The ledger follows the thread: no takeover
        parts.insert(1, '## You keep your part in the fleet\n' + role)
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        about = command('cc-handover', old, '--turns', '1', '--why', 'the account was full')
        parts.append('## Folder, files, tasks\n' + about[about.index('## From'):])
    parts += [read(CC/'fleet'/x/old)[-3000:] for x in ('todo', 'log')]
    path = place(thread)/'note.md'
    whole = '\n\n'.join(p for p in parts if p) + '\n'
    atomic(path, whole)
    keep_looks(old, me, thread, was)
    print(whole if len(whole) <= LINES else
          f'{whole[:LINES]}\n[... {len(whole) - LINES} more characters are in {path}]')


def keep_looks(old, me, thread, was):
    """The new session has the colour of the old one, and its record"""
    if not ID.fullmatch(me):
        return
    save(THREADS/f'{me}.json', dict(known(old) or {}, thread=thread, sid=me, driver='claudeAgent',
                                    name=was['name'], cwd=was['cwd']))
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        hue = subprocess.run([BIN/'cc-colour', '--name', old], capture_output=True, text=True,
                             timeout=10).stdout.strip()
        if re.fullmatch(r'[a-z]+', hue):
            path = CC/'session-colours-auto'
            if me not in read(path):
                with path.open('a') as f:
                    f.write(f'{me}\t{hue}\n')


def main(args):
    if args[:1] == ['ask'] and len(args) == 6:
        ask(*args[1:], sys.stdin.read())
    elif args[:1] == ['run'] and len(args) == 2:
        run(args[1])
    elif args[:1] == ['stay'] and len(args) == 2:
        check(args[1].startswith('thread:'), 'stay needs the whole thread id')
        place(args[1]).mkdir(parents=True, exist_ok=True)
        (place(args[1])/'stay').touch()
    elif args == ['note']:
        note()
    elif args == ['watch']:
        watch()
    elif args == ['again']:
        again()
    else:
        raise ValueError('ask KIND WANT FROM TO SID, run THREAD, stay THREAD, watch, again or note')


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main(sys.argv[1:])
    except (ValueError, KeyError) as error:
        sys.exit(f't3_move: {error}')
