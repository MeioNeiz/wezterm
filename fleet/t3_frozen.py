"""What reaches a T3 thread that is handing over, and a handover cut short.

A blocked prompt is a turn to T3, with no word on why nothing came of it. T3 runs all its Codex
threads in one process, so the hook knows them by the reservation, and keeps what it blocks
(blocked.keep). Here that goes on: to the successor once it has accepted, back to the source if
it never does. What was typed in the source's window and not sent: t3_left."""
import contextlib
import fcntl
import subprocess
import time
import uuid

import t3_safety
from blocked import consuming, drop, kept, sender
from codex_fleet import ID, TRANSFERS, check, data, frozen_at, lock
from t3_client import T3Error, message
from t3_view import busy, clean

NOTHING_DONE = {'user_message', 'notification', 'checkpoint'}
SETTLING = 10  # s for a blocked turn to end
WARM = 3600


def held_up(t, shell):
    """Why a thread between turns is not done yet. T3 calls the parent of a subagent idle"""
    if t.active() or t.pending():
        return ''
    work = [clean(r.get('title')) for r in shell.rows(under=t.id) if busy(r)]
    if work:
        return f"its turn is over but a subagent still works: {', '.join(work[:3])}"
    if t.in_background():
        return 'its turn is over but a background task still runs'
    n = len(t.queued())
    return f"its turn is over but {n} message{'s wait' if n > 1 else ' waits'} in " \
        'its queue: send or take back' if n else ''


def blocked_turns(t3, now, seen, since):
    """Whether the turns of a Codex since then are all of prompts its hook blocked"""
    t = t3.whole(now.thread)
    turns = [r for r in t.ordered() if r['ordinal'] > int(seen.split()[1])]
    check(turns, 'its last turn changed')
    for r in turns:
        did = {i['type'] for i in t.turnItems.values() if i.get('runId') == r['id']} - NOTHING_DONE
        check(r['status'] == 'completed' and not did, f"turn {r['ordinal']} was not blocked")
    n = len(kept(now.sid, since))
    check(len(turns) <= n, f'{len(turns)} turns, {n} of them blocked')


# what was blocked

def last_ran(t, e):
    """When a turn of it last reached the model. A blocked one is a turn to T3 all the same"""
    seen = e['origins'][e['source']][1].split()
    upto = int(seen[1]) if t.id == e['threads'][e['source']] and seen[0] == 't3' else float('inf')
    return t.ended_last(r for r in t.runs.values() if r['ordinal'] <= upto)


def give(t3, tid, e, k, text):
    """The same id each time, so that T3 takes it once"""
    mid = str(uuid.uuid5(uuid.UUID(e['token']), f"{k['at']} {k['text']}"))
    t = t3.thread(tid)
    if t.has_message(mid):
        return
    check(tid in t3.shell.threads, 'its thread is archived')
    works = t.active() and tid != e['threads'][e['source']]
    check(works or time.time() - last_ran(t, e) < WARM, t3_safety.COLD)
    t3_safety.guard(t)()
    message(t3.client, tid, mid, text, 'frozen:' + mid, by='user')


def passed_on(e, k):
    name = e['names'][e['source']]
    if sender(k['text']) == 'unnamed sender':
        return f"Sent to {name} after it handed its work over to you:\n\n{k['text']}"
    return f"{k['text']}\n\n(Sent to {name} after it handed its work over to you.)"


def forward(e, asking, tell):
    """What came since the successor read what it had missed. False if some is left"""
    sid = e['source']
    if not e.get('threads', {}).get(sid) or not kept(sid, frozen_at(e, sid)):
        return True
    from agent_mail import heir
    with consuming(sid):
        found, since, given = kept(sid), frozen_at(e, sid), 0
        try:
            with asking() as t3:
                # It may have handed over since
                to = heir(dict(kind='t3', id=e['threads'][sid])) or {'id': e['thread']}
                for k in found:
                    if k['at'] > since:
                        give(t3, to['id'], e, k, passed_on(e, k))
                    given += 1
        except (T3Error, t3_safety.Refused, ValueError, OSError, KeyError,
                subprocess.SubprocessError) as error:
            why = str(error)
        else:
            why = ''
        drop(sid, given, since)
    if why:
        tell(f"{e['names'][sid]} works on in T3", f'{len(found) - given} sent to the old thread '
             f'were not passed on ({why}). They are in ~/.codex/fleet/frozen/{sid}')
    return not why


def give_back(t3, e):
    """To a source that has the work again: what it was sent while frozen. Whether all went"""
    sid = e['source']
    tid = e.get('threads', {}).get(sid)
    if not tid:
        return False
    with contextlib.suppress(Exception):  # it waits in the mail as before
        if time.time() - last_ran(t3.thread(tid), e) < WARM:
            mail_again(tid)
    with consuming(sid):
        found, since, given = kept(sid), frozen_at(e, sid), 0
        try:
            check(found, 'nothing kept')
            for k in found:
                if k['at'] > since:
                    give(t3, tid, e, k, k['text'])
                given += 1
        except (T3Error, t3_safety.Refused, ValueError, OSError):
            return False
        finally:
            drop(sid, given, since)
    return True


def mail_again(tid):
    """T3 was not given it while the thread was frozen, and nothing else tries again"""
    import agent_mail
    for m in agent_mail.unread(dict(kind='t3', id=tid, host=agent_mail.host())):
        if not agent_mail.DONE & set(agent_mail.receipts(m['id'])):
            agent_mail.hand_over(m, False, None)


# a launch cut short

def launching(token):
    """Whether the cc-spawn of that reservation still runs, though what started it is gone"""
    out = subprocess.run(['ps', '-axww', '-o', 'args='], capture_output=True, text=True,
                         errors='replace').stdout
    return any(token in line and 'cc-spawn' in line for line in out.splitlines())


def launched(t3, e):
    """The thread that was given the brief, if there is one"""
    for row in t3.shell.rows():
        if row['title'] == e.get('title'):
            t = t3.thread(row['id'])
            if any(e['token'] in (m.get('text') or '') for m in t.messages.values()):
                return t.id
    return ''


def resolve(e, asking, panes):
    """A reservation whose launch never said how it ended: that thread is waited for as any
    other, or the source has its work back. The reservation as it is then, None without one"""
    while launching(e['token']):
        time.sleep(1)
    with asking() as t3:
        thread = launched(t3, e)
    with lock('transfer'):
        now = data(TRANSFERS/e['source'])
        if now.get('token') != e['token'] or now['state'] not in ('dispatching', 'uncertain'):
            return now if now.get('token') == e['token'] else None
        if thread:
            now.update(state='pending', thread=thread, pane=panes(thread), unsure=True)
        return now


def watched(folder, token):
    """Whether a process sees to it"""
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with (folder/f'{token}.lock').open('a') as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    return False


def unwatched(folder):
    """Sources frozen on the way into T3 that nothing sees to any more, after a reboot say"""
    for path in TRANSFERS.glob('*'):
        with contextlib.suppress(OSError, ValueError):
            e = data(path) if ID.fullmatch(path.name) else {}
            if e.get('into') == 't3' and e.get('state') != 'accepted' and \
                    path.name == e.get('source') and path.name in e.get('names', {}) and \
                    time.time() - e.get('created', 0) < 86400 and \
                    ID.fullmatch(e.get('token', '')) and not watched(folder, e['token']):
                yield e
