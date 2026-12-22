"""An explicit Claude leader --new can only dispatch after its own clean Stop."""
import contextlib
import os
from pathlib import Path
import re
import sys
import time

import context_budget
import coordinator
from codex_fleet import (ID, ROOT, STATE, TRANSFERS, atomic, check, data, lock,
                         process, read, same_directory, transfer, verify)

REQUESTS = ROOT/'claude-stop'


def launch_flags(row):
    """Only inspect the verified Claude process. Never copy prompt or settings text."""
    if not sys.platform.startswith('linux'):
        return []
    pid = row[6]
    proc = Path('/proc')/pid
    identity = process(pid)
    check(identity and identity['foreground'] and proc.stat().st_uid == os.getuid(),
          'cannot verify Claude launch process')
    raw = (proc/'cmdline').read_bytes()
    check(raw and process(pid) == identity, 'Claude launch process changed')
    args = iter(raw.partition(b'\0--\0')[0].split(b'\0')[1:])
    flags = {}
    # Parse the cc-spawn preamble only. An unfamiliar switch can consume
    # another argument, so never search past it for apparent options.
    for arg in args:
        if not arg.startswith(b'--'):
            break
        key, eq, value = arg.partition(b'=')
        if key in (b'--dangerously-skip-permissions', b'--fork-session'):
            continue
        if key not in (b'--name', b'--session-id', b'--permission-mode', b'--resume',
                       b'--model', b'--effort'):
            break
        if not eq:
            value = next(args, b'')
        if key not in (b'--model', b'--effort'):
            continue
        if key == b'--model':
            # cc-spawn treats --model codex as a provider switch.
            model = rb'[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}(?:\[1m\])?'
            valid = value != b'codex' and re.fullmatch(model, value)
        else:
            valid = value in (b'low', b'medium', b'high', b'xhigh', b'max')
        check(valid and key not in flags,
              'invalid or ambiguous Claude launch ' + key.decode())
        flags[key] = value
    return [part.decode('ascii') for pair in flags.items() for part in pair]


@contextlib.contextmanager
def boundary(row):
    """Exclude independent checks until reservation freezes the old leader."""
    sid, _, _, _, pane, cwd = row[:6]
    root = next((p for p in (Path(cwd), *Path(cwd).parents)
                 if (p/coordinator.LEDGER).is_file()), None)
    check(root, 'missing coordinator ledger')
    s = data(root/coordinator.LEDGER)
    check(s['leader'] == sid and same_directory(root, s['root']),
          'coordinator changed')
    if pane != '-':
        check(coordinator.visible().get(pane) == s['workspace'],
              'leader outside workspace')
    with coordinator.check_guard(root, s['role'], recovery=True):
        check(all(t['state'] != 'checking' for t in s['tasks'].values()),
              'reconcile outstanding verification before handing over')
        yield


def queue(row, options, dry):
    sid, pane = row[0], row[4]
    path = REQUESTS/sid
    with lock('transfer'), boundary(row):
        current = verify(pane, sid, 'actor')
        state = read(STATE/pane).split('\t')
        check(os.getenv('CLAUDE_CODE_SESSION_ID') == sid
              and not os.getenv('CODEX_THREAD_ID') and current == row
              and (row[2] == 'busy' or row[2:4] == ['waiting', 'Bash'])
              and len(state) == 4 and state[0] in ('working', 'asking')
              and state[3] == sid, 'need active Claude leader')
        check(not (TRANSFERS/sid).exists() and not path.exists(),
              'handover already requested, check cc-codex status')
        flags = launch_flags(current)
        if dry:
            print('Would request named Claude transfer at Stop. Source retained.')
            print('Claude would use', ' '.join(flags) or 'account defaults')
            return
        atomic(path, dict(row=row, options=options, launch=flags, created=time.time()))
    print('Requested named Claude transfer at the next clean Stop. End this turn '
          'now and stay inactive. Source retained. Check cc-codex status for receipt.')


def dispatch(sid, suffix, stamp):
    """The resident hook has consumed this request. Never retry a failed launch."""
    check(ID.fullmatch(sid) and suffix.isdigit() and stamp.isdigit(), 'bad Stop')
    path = REQUESTS/(sid+'.'+suffix)
    try:
        request = data(path)
        path.unlink()
        old = request['row']
        pane = old[4]
        check(old[0] == sid and os.getenv('WEZTERM_PANE') == pane
              and -1 <= int(stamp) - request['created'] <= 300, 'stale Stop')
        # Claude updates its registry after the Stop hook returns.
        time.sleep(1)
        row = verify(pane, sid, 'source')
        check(row[2] == 'idle' and row[4:7] == old[4:7] and row[8] == old[8]
              and context_budget.role(row[5], sid) == 'coordinator',
              'Claude leader changed')
        if 'launch' in request:
            check(launch_flags(row) == request['launch'], 'Claude launch changed at Stop')
        transfer([row], 'new', 'claude', '', **request['options'], dry=False,
                 stopped=stamp)
    except Exception as exc:
        atomic(ROOT/'errors'/sid, 'Claude handover paused. ' + str(exc))
