"""Foreground watcher. Only the registered leader makes project decisions."""
import os
from pathlib import Path
import subprocess as sp
import time
import uuid

from codex_fleet import (CC, RECORDS, ROOT, TRANSFERS, atomic, check, data, lock,
                         one, run, sandbox, verify)
import coordinator as coord
import coord_t3

WAKE = ('Continue the authorised coordinator queue. Run cc-codex coord review and status. '
        'Check fresh evidence, verify results independently, reconcile failures and continue '
        'unblocked work. Respect holds and existing attempts. Report decisions requiring Jacob. '
        'No new authority to dispatch, retry or change scope.')
OPEN = ('assigned', 'progress')


def step(s, a, me):
    """Leader-owned work does not require a synthetic worker or a dispatch."""
    steps = s.setdefault('steps', {})
    old = steps.get(a.key)
    text = one(a.text)
    check(coord.NAME.fullmatch(a.key) and text and a.key not in s['tasks'],
          'need distinct step key and evidence or next action')
    check(old or a.state == 'ready', 'record the next action before closing or blocking it')
    check(not old or old['state'] != 'done', 'completed step, use a new key')
    check(not old or (old['state'], old['text']) != (a.state, text), 'unchanged step')
    revision = uuid.uuid4().hex
    if a.on_stop:
        check(not coord_t3.thread_of(me),
              'T3 has no continuation on stop: coord watch --wake continues a T3 leader')
        check(a.state == 'ready' and coord.provider(me) == 'codex',
              'native continuation requires a ready Codex leader step')
        check(not sandbox(), 'arming a native continuation requires authorised host visibility')
        verify(me[4], me[0], 'actor')
        check(coord.visible().get(me[4]) == s['workspace'], 'leader outside workspace')
        r = data(RECORDS/(me[0]+'.json'))
        check(r['status'] == 'busy' and r.get('promptAt'), 'arm only during an active turn')
        ticket = ROOT/'continuations'/me[0]
        previous = data(ticket)
        check(previous.get('promptAt') != r['promptAt'], 'already armed this turn')
        atomic(ticket, dict(root=s['root'], key=a.key, revision=revision,
                            promptAt=r['promptAt'], startedAt=r['startedAt']))
    steps[a.key] = dict(state=a.state, text=text, revision=revision, native=a.on_stop)
    s['updates'].append(f'Leader step {a.key} {a.state}. {text}')


def stop_reason(r, payload):
    """Consume a private one-turn opt-in. No project text becomes a user prompt."""
    from context_budget import fresh
    sid = r['sessionId']
    path = ROOT/'continuations'/sid
    ticket = data(path)
    if not ticket:
        return ''
    path.unlink()
    if (payload.get('stop_hook_active') or payload.get('background_tasks') or
            r.get('armed') or not r.get('last') or r['last'].rstrip().endswith(('?', 'FLEET_HANDOVER_READY')) or
            (CC/'fleet/hold'/sid).exists() or (TRANSFERS/sid).exists() or
            ticket['promptAt'] != r.get('promptAt') or ticket['startedAt'] != r['startedAt'] or
            not fresh(r) or not r.get('usage') or not r.get('budget') or
            r['usage'][2] >= r['budget'][1]):
        return ''
    root = Path(ticket['root'])
    if not Path(r['cwd']).resolve().is_relative_to(root):
        return ''
    s = data(root/coord.LEDGER)
    active = s.get('steps', {}).get(ticket['key'], {})
    if (s.get('leader') != sid or s.get('root') != str(root) or s.get('decisions') or
            active.get('state') != 'ready' or active.get('revision') != ticket['revision']):
        return ''
    return ('Review cc-codex coord status. Continue the already authorised ready leader step '
            'to its stated finish, verify the result and record evidence with coord step. '
            'If blocked, record why and stop. No new authority to delegate or change scope.')


def observation(s, t, rows, now, stale):
    """Return a stable event and an explanation. Silence never proves completion."""
    state = t['state']
    if state not in OPEN:
        return state, {
            'planned': 'review dispatch authority',
            'uncertain': 'delivery uncertain, reconcile before retry',
            'done': 'worker reported completion, independently verify',
            'checking': 'check reserved, inspect if interrupted',
            'blocked': 'worker blocked, review evidence',
            'failed': 'review failure before retry or reassignment',
            'verified': 'independent check passed',
        }[state]
    try:
        row = coord.find_worker(t, rows, s)
    except coord_t3.Away as exc:
        return '', str(exc)
    except ValueError as exc:
        if not t.get('sid') and now - t['since'] < 60000:
            return '', 'awaiting first registration and report'
        return 'missing', 'needs reconciliation. ' + str(exc)
    sid, name, status, detail, pane, _, _, updated, _ = row
    if (CC/'fleet/hold'/sid).exists():
        return 'held', 'worker held, only Jacob can release'
    if status in ('waiting','asking','errored'):
        return status, f'{name} {status} {detail}'.strip()
    last = max(t['since'], t.get('reported', 0), t.get('collected', 0))
    if status == 'idle' and int(updated) > last:
        if not t.get('sid'):
            return 'unbound', 'idle without first report, check launch identity'
        return 'idle-' + updated, 'idle with fresh activity, inspect reply before collecting'
    if now - last >= stale * 1000:
        return 'stale-' + str(last), f'no report for {stale}s or more, worker {status}, reconcile before retry'
    return '', f'{name} {status}, awaiting report'


def observations(s, rows, stale):
    now = int(time.time()*1000)
    return {k: observation(s, t, rows, now, stale) for k,t in s['tasks'].items()}


def readiness(s, rows, stale):
    events, lines = [], []
    for key, (event, message) in observations(s, rows, stale).items():
        t = s['tasks'][key]
        lines.append(f"{key} [{t['state']}] {message}")
        if t['history'] and t['state'] in ('progress','failed','blocked','done','verified'):
            lines.append('  Evidence ' + t['history'][-1][:400])
        if event and event != 'checking':
            events.append([key, t.get('attempt') or t.get('plan'), event])
    for key, item in s.get('steps', {}).items():
        if item['state'] != 'done':
            lines.append(f"Leader step {key} [{item['state']}] {item['text']}")
        if item['state'] == 'ready' and not item['native']:
            events.append([key, item['revision'], 'ready'])
    return events, lines


def wake(s, rows, events, save):
    sid = s['leader']
    check(not (TRANSFERS/sid).exists(), 'source frozen, waiting for cancellation or accepted takeover')
    thread = s.get('thread')
    if thread:
        leader = coord_t3.live(thread)
        check(leader[0] == sid, 'the leader has a new session, waiting for its next command')
    else:
        matches = [r for r in rows if r[0] == sid]
        check(len(matches) == 1, 'leader absent or ambiguous, waiting for restart')
        leader = matches[0]
    check((thread or coord.provider(leader) == 'codex') and leader[5] and
          coord.project(leader[5]) == Path(s['root']), 'need a Codex or T3 leader in this checkout')
    check(not (CC/'fleet/hold'/sid).exists(), 'leader held')
    check(leader[2] == 'idle', 'leader ' + leader[2] + ', waiting for idle')
    record = (dict(startedAt=thread, promptAt=coord_t3.turns(leader)) if thread
              else data(RECORDS/(sid+'.json')))
    previous = s.get('wake', {})
    identity = [sid, record['startedAt']]
    if previous.get('state') == 'uncertain':
        raise ValueError('uncertain wake, inspect the leader before coord acknowledge')
    # Do not wake repeatedly on each Stop, or when another task merely goes busy.
    if previous.get('identity') == identity:
        if previous['state'] == 'sent' and record.get('promptAt', 0) == previous.get('promptAt'):
            return 'no new action, awaiting prompt activity after send. Inspect before coord acknowledge'
        if not any(event not in previous['events'] for event in events):
            return 'no new action'
    elif (not any(event[2] == 'ready' for event in events)
          and all(t['state'] == 'verified' for t in s['tasks'].values())):
        return 'no outstanding work'
    check(coord.placed(leader, coord.visible(), s), 'leader outside workspace')
    check(coord.proof(leader, 'to')[2] == 'idle', 'leader changed')
    # Record intent before touching the mux. A crash or partial paste cannot replay.
    s['wake'] = dict(identity=identity, events=events, state='uncertain',
                     promptAt=record.get('promptAt', 0), at=int(time.time()))
    save()
    if thread:
        coord_t3.give(leader, WAKE, str(uuid.uuid4()))
    else:
        run('wz', 'send', '--idle', '--enter', sid, WAKE)
    s['wake']['state'] = 'sent'
    save()
    return 'continuation sent once to ' + sid


def watch(root, a):
    check(not sandbox(), 'watch requires authorised host visibility')
    check(a.interval >= 2 and a.stale > 0, 'interval must be at least 2s and stale must be positive')
    path = root/coord.LEDGER
    check(path.is_file() and path.resolve().is_relative_to(root), 'missing or invalid ledger')
    initial = data(path)
    first = initial['leader']
    caller = os.getenv('CODEX_THREAD_ID') or os.getenv('CLAUDE_CODE_SESSION_ID')
    if caller:
        me = coord.actor(root, coord.roster())
        check(me[0] == first, 'only leader or operator can watch')
    if caller and coord_t3.thread_of(me):
        check(coord.placed(me, coord.visible(), initial), 'watch in the project workspace')
    else:
        anchor = os.getenv('WEZTERM_PANE')
        check(anchor and coord.visible().get(anchor) == initial['workspace'],
              'watch in the project workspace')
    previous = None
    while True:
        try:
            with coord.ledger(root) as (s, save):
                check(s and s['workspace'] == initial['workspace'], 'ledger or workspace changed')
                rows = coord.roster()
                events, lines = readiness(s, rows, a.stale)
                if a.wake:
                    if caller and s['leader'] != caller:
                        print('Leader changed, retiring previous watcher.', flush=True)
                        return
                    with lock('transfer'):
                        check(s['leader'] in (first, coord.successor(first)), 'unrelated leader')
                        try:
                            lines.append(wake(s, rows, events, save))
                        except (ValueError, OSError, sp.SubprocessError) as error:
                            if a.once:
                                raise
                            lines.append('Wake blocked. ' + str(error))
                report = '\n'.join(lines) or 'empty queue'
        except (ValueError, OSError, sp.SubprocessError) as error:
            if a.once:
                raise
            report = 'Watch blocked. ' + str(error)
        if report != previous:
            print(report, flush=True)
            previous = report
        if a.once:
            return
        time.sleep(a.interval)
