"""Read-only fleet visibility. Process hints never create routable identities."""
import json
import os
import subprocess as sp
import time

from codex_fleet import (BIN, CACHE, CC, ID, LIVE, MAP, RECORDS, TRANSFERS, cold_at, data,
                         launch_note, read, owns_process, registrations, sandbox, valid,
                         previous_settings, claim_pane, displayed_status)
from context_budget import visible


def snapshot():
    rows = read(CACHE/'fleet-digest').splitlines()
    if rows and rows[0][1:].isdigit() and 0 <= time.time()-int(rows[0][1:]) <= 15:
        return [line.split('\t') for line in rows[1:]]
    return []


def describe(r):
    text = measurement(r)
    if r.get('status') in ('idle', 'errored', 'waiting') and r.get('statusUpdatedAt'):
        if time.time() >= cold_at(r['sessionId'], r['statusUpdatedAt']):
            return text + ' | cold, fresh handover required'
    return text


def measurement(r):
    u = visible(r)
    if not u:
        if r.get('scanError'):
            return 'context unavailable, rollout error ' + r['scanError']
        if r.get('usage'):
            return 'context expired'
        return 'context unknown, waiting for a measured request and window'
    pct, window, used = u
    kind = 'last' if r['status'] == 'idle' else 'used'
    age = max(0, int(time.time()-r['sample']))
    model = r.get('model') or 'model unknown'
    source = r.get('source') or 'token_count'
    return f'{kind} {pct}% ({used:,}/{window:,}) {model} {source} {age}s ago'


def transfer_labels():
    labels = {}
    launches = {}
    for path in TRANSFERS.glob('*'):
        if not ID.fullmatch(path.name):
            continue
        try:
            entry = data(path)
            state = entry['state']
            pane = entry.get('pane','?')
            labels[path.name] = (f'source frozen, transfer {state} to pane {pane}'
                                 + launch_note(entry))
            receiver = entry.get('receiver') or ''
            if state in ('pending', 'uncertain') and ID.fullmatch(receiver):
                label = ('awaiting handover acceptance' if state == 'pending'
                         else 'delivery uncertain, reconcile before retrying')
                if entry.get('delivery') == 'paste':
                    label += ', brief pasted without Enter at dispatch'
                elif entry.get('delivery') == 'confirmed':
                    label += ', brief delivery confirmed'
                labels.setdefault(receiver,label)
            elif (state == 'pending' and not receiver and entry.get('provider') == 'codex'
                  and ID.fullmatch(entry.get('token',''))):
                # A new Codex launch has no receiver UUID until it claims the brief.
                labels[(str(pane), entry['token'])] = 'awaiting handover acceptance'
                launches[entry['token']] = entry
        except (KeyError, TypeError, ValueError, OSError):
            labels[path.name] = 'source frozen, check transfer record'
    return labels, launches


def report(doctor=False):
    limited = sandbox()
    rows = snapshot()
    failed = False
    panes = None
    if limited:
        print('Sandbox-limited visibility. Host roster for discovery only. Host checks require approval.')
        host = CACHE/'fleet-live'
        if not host.exists() or not 0 <= int(time.time())-int(host.stat().st_mtime) < 30:
            print('Host roster missing or expired. Cannot establish activity or vacancy.')
            return
        active = {r[4]:r[0] for r in (line.split('\t') for line in read(host).splitlines())
                  if len(r) >= 9 and r[4].isdigit()}
    else:
        try:
            out = sp.check_output([BIN/'wzcli','list','--format','json'], text=True, timeout=7,
                                  stderr=sp.PIPE)
            panes = {str(p['pane_id']) for p in json.loads(out)}
            print(f'Host mux reachable, {len(panes)} panes.')
        except (OSError, sp.SubprocessError, ValueError, KeyError, TypeError):
            print('Host mux check failed. Run bin/cc-bridge-check for details.')
            failed = True
        active = {r['pane']:r['sessionId'] for r in registrations()}
        try:
            list(registrations(True, strict=True))
        except ValueError as error:
            print(error)
            failed = True
    caller = os.getenv('CODEX_THREAD_ID', '')
    if ID.fullmatch(caller) and caller not in active.values():
        if (RECORDS/(caller+'.json')).exists():
            print('Issuing thread missing from the current roster. Recheck host visibility before routing.')
        else:
            print('Issuing thread has no fleet registration. A native history is sufficient for '
                  'cc-codex observe UUID only. No routing or coordinator takeover. '
                  'Use a managed foreground tab for future assignments.')
    if not rows:
        print('Picker digest missing or expired. Unregistered terminals unknown.')
    hints = {r[1]:r for r in rows if len(r) == 7 and r[0] == '#picker'}
    modes = {r[1]:r[2] for r in rows if len(r) == 3 and r[0] == '#codex-mode'}
    inactive = {r[1]:r[2] for r in rows if len(r) == 3 and r[0] == '#inactive'}
    transfers, launches = transfer_labels()
    count = 0
    for path in sorted(LIVE.glob('*.json')):
        pane = path.stem
        try:
            live = data(path)
            sid = live['sessionId']
            if (not ID.fullmatch(sid) or live['pane'] != pane or not pane.isdigit()
                    or type(live['pid']) is not int or live['pid'] < 1):
                raise ValueError()
            if active.get(pane) != sid:
                # A reaped hook may have no #inactive hint. Only the host
                # can distinguish a missing pane from a previous occupant.
                if pane in hints and (panes is None or pane in panes):
                    continue
                if inactive.get(pane) == sid and (RECORDS/(sid+'.json')).is_file():
                    continue
                if panes is not None and pane not in panes:
                    print(f'Pane {pane} closed, previous Codex registration ignored')
                elif panes is not None and not owns_process(live):
                    print(f'Pane {pane} inactive, previous Codex registration ignored')
                else:
                    print(f'Pane {pane} registration unconfirmed or stale')
                continue
            if panes is not None and pane not in panes:
                print(f'Pane {pane} missing from host mux')
                failed = True
                continue
            r = data(RECORDS/(sid+'.json'))
            if (read(MAP/pane) != sid or any(r[k] != live[k] for k in
                    ('pid','birth','pane','sessionId')) or (not limited and not valid(r))):
                raise ValueError()
            count += 1
            previous_settings(r)
            reviewer = r.get('reviewer') or 'unknown'
            effort = r.get('effort') or 'unknown'
            status = displayed_status(r)
            if status == 'waiting' and reviewer == 'auto_review':
                status = 'reviewing'
            from context_budget import role
            owner = role(r['cwd'], sid)
            if owner == 'unknown':
                owner = 'role unknown, check coordinator ledger'
                failed = True
            token = r.get('inherited')
            launch = claim_pane(r, launches.get(token))
            transfer = transfers.get(sid) or transfers.get((launch, token))
            if transfer:
                owner += ', ' + transfer
            if (CC/'fleet/hold'/sid).exists():
                owner += ', on hold'
            work = r.get('work', {}).get('state')
            if work in ('open','blocked','paused','done'):
                owner += ', work ' + work
            print(f"Pane {pane} managed {r['name']} {status}  {describe(r)}  {owner}, effort {effort}, reviewer {reviewer}")
            if r.get('scanError'):
                failed = True
        except (TypeError, KeyError, ValueError, OSError):
            print(f'Pane {pane} invalid or inconsistent registration')
            failed = True
    for pane, hint in hints.items():
        if pane in active or (panes is not None and pane not in panes):
            continue
        state = 'exec' if hint[2] == 'exec' else 'possibly waiting before first prompt or pre-hook, state unknown'
        if hint[2] == 'interactive':
            launch = {'default':'default launch, shared server possible',
                      'remote':'remote launch, check hook location',
                      'no-daemon':'local launch, check first prompt or hook registration'}.get(modes.get(pane))
            if launch:
                state = launch + ', activity unknown'
        print(f"Pane {pane} unregistered {hint[3] or hint[4]} ({state}), display only")
    for pane, sid in inactive.items():
        if pane not in hints and pane not in active and ID.fullmatch(sid) and (RECORDS/(sid+'.json')).exists():
            label = 'closed' if panes is not None and pane not in panes else 'inactive, shell or closed'
            print(f'Pane {pane} {label}, previous Codex registration ignored')
    if not count:
        print('No managed Codex workers confirmed in this view.')
    if doctor and failed:
        raise ValueError('host or registration checks failed')
