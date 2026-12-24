"""`wz send --stop REASON`: ends the turn a T3 thread is on, and the message starts the next one,
before all that waits. One command to T3 (`restart_active`), so there is no moment with the
turn stopped and nothing said. docs/tools.md"""
import contextlib
import json
import os
import time

import t3_safety
import t3_spawn
from codex_fleet import ROOT, TRANSFERS, check, data
from t3_client import T3Error, Uncertain, new_id
from t3_view import ACTIVE

BEGIN = 6  # s for a turn that is starting to run: it cannot be stopped before that
SHOWN = 15


def handing_over(t):
    for path in TRANSFERS.glob('*'):
        try:
            e = data(path)
        except (OSError, json.JSONDecodeError):
            continue
        if e.get('thread') == t.id and e.get('state') not in ('accepted', None):
            return True
    return (ROOT/'into-t3'/f'{t.sid()}.json').exists()


@contextlib.contextmanager
def untold(mid):
    """Whoever stops a job of its own knows: the watcher must not see it stopped and say so.
    Put back when the stop does not come about"""
    path = t3_spawn.pending()/f'{mid}.json'
    try:
        note = json.loads(path.read_text())
    except (OSError, ValueError):
        note = {}
    mine = note and note.get('parent') == t3_spawn.parent()
    if mine:
        path.unlink(missing_ok=True)
    try:
        yield
    except Uncertain:
        raise
    except T3Error:
        if mine:
            t3_spawn.write(path, note)
        raise


def running(t3, tid, name):
    """The turn to stop, None when it is on none"""
    end = time.monotonic() + BEGIN
    while True:
        t = t3.thread(tid)
        t3_safety.check(t.sid(), t.driver(), t.last_status(), t.ran())
        check(not t.pending(), f'{name} waits for an answer or a permission, which a stop would '
              'throw away. Without --stop it is the next turn')
        check(not t.compacting(), f'{name} is compacting')
        check(not handing_over(t), f'{name} is handing over, leave it be')
        run = t.active()
        if not run or run['status'] == 'running':
            return run
        check(time.monotonic() < end, f'{name} is still starting, try again in a moment')
        time.sleep(0.3)


def became(t3, tid, mid, old):
    """The run the message went to, and whether that stopped the old one, once T3 shows both"""
    end = time.monotonic() + SHOWN
    while True:
        t = t3.thread(tid)
        run = next((r for r in t.runs.values() if r.get('userMessageId') == mid), None)
        was = (t.runs.get(old) or {}).get('status')
        # Codex's is started again under the same id, Claude's is another run
        if run and (run['id'] == old or was not in ACTIVE) or time.monotonic() > end:
            return run, bool(run) and (run['id'] == old or was in ('interrupted', 'cancelled'))
        time.sleep(0.3)


def stop(want, sid, reason, text):
    from messaging import attributed
    from t3_link import asking, find, fold, named
    reason = ' '.join(reason.split())
    check(reason, '--stop needs a reason, which the agent reads')
    check(text.strip(), 'empty message')
    with asking() as t3:
        t = find(t3, want)
        tid, name, mid = t.id, fold(named(t.thread)), new_id()
        check(sid in ('', '-', t.sid()), 'the thread has moved to another session, try again')
        check(os.getenv('T3CODE_THREAD_ID') != tid, 'that is yourself')
        end, tries = time.monotonic() + BEGIN, 0
        while True:
            run = running(t3, tid, name)
            said = f'I stopped your turn: {reason}' if run else \
                f'I meant to stop you, but your turn had ended: {reason}'
            mode = {'type': 'restart_active', 'targetRunId': run['id']} if run else \
                {'type': 'queue_after_active'}
            note = t3_spawn.promise(tid, mid, name)
            try:
                with untold(run['userMessageId']) if run else contextlib.nullcontext():
                    t3_spawn.settle(lambda: t3.client.command(
                        'message.dispatch', f'wz-stop{tries}:{mid}', threadId=tid, messageId=mid,
                        text=attributed(f'{said}\n\n{text}'), attachments=[], dispatchMode=mode,
                        createdBy='agent', creationSource='web'))
                break
            except Uncertain:
                raise ValueError('T3 has not confirmed it, look before you send it again') from None
            except T3Error:
                # A plain no, so nothing went. Marked as running, a turn can still be a moment
                # from taking anything
                if note:
                    note.unlink(missing_ok=True)
                if time.monotonic() > end:
                    raise
            tries += 1
            time.sleep(0.5)
        if note:
            t3_spawn.start_watch()
        if not run:
            return f'{name}: given to T3 as a turn, it was on none to stop'
        went, stopped = became(t3, tid, mid, run['id'])
    if stopped:
        return f'{name}: turn stopped, and this starts the next one'
    if went and went['status'] != 'queued':
        return f'{name}: its turn had just ended, so this is the next one'
    return f'{name}: T3 has it, but does not show the turn stopped yet. Look before you send again'
