"""Read-only observation of a named native thread. Never infer a target pane."""
import argparse
from datetime import datetime, timezone
import time

from codex_fleet import ID, RECORDS, check, scan
from context_budget import fresh


def describe_thread(record):
    sid = record['sessionId']
    check(ID.fullmatch(sid), 'supply the full native Codex UUID')
    scan(record, observe=True)
    if not record.get('offset'):
        return 'no complete local history'
    stamp = record['activity']
    age = time.time() - stamp
    state = {'started':'turn started', 'task_complete':'turn completed',
             'turn_aborted':'turn interrupted', 'error':'error recorded'}.get(
                 record['lifecycle'], 'no turn signal')
    if age < -5 or not stamp:
        state = 'unknown, invalid activity clock'
    elif age > 300 and record['lifecycle'] == 'started':
        state = 'stale open turn, activity unknown'
    when = datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec='seconds')
    registration = ('fleet record exists, verify with cc-roster'
                    if (RECORDS/(sid+'.json')).is_file() else 'unregistered')
    context = 'no fresh measurement'
    if record.get('usage') and fresh(record):
        pct, window, used = record['usage']
        context = f'last {pct}% ({used:,}/{window:,})'
    return (f"{when} {state}, {record['turns']} turns, {record['requests']} token records, "
            f"{context}, {record.get('model') or 'unknown model'}, "
            f"{record.get('effort') or 'unknown effort'}, {registration}, observation only")


def main(argv):
    parser = argparse.ArgumentParser(prog='cc-codex observe')
    parser.add_argument('ids', nargs='+')
    parser.add_argument('--follow', action='store_true')
    parser.add_argument('--interval', type=int, default=10)
    opts = parser.parse_args(argv)
    check(opts.interval >= 2, 'interval must be at least two seconds')
    records = {sid:dict(sessionId=sid) for sid in opts.ids}
    check(all(ID.fullmatch(sid) for sid in records), 'supply native Codex UUIDs')
    previous = {}
    while True:
        for sid, record in records.items():
            try:
                status = describe_thread(record)
            except (ValueError, KeyError, OSError, AttributeError, TypeError) as error:
                if not opts.follow:
                    raise
                status = 'observation unavailable, check local history. ' + type(error).__name__
            if previous.get(sid) != status:
                print(sid, status, flush=True)
                previous[sid] = status
        if not opts.follow:
            return
        time.sleep(opts.interval)
