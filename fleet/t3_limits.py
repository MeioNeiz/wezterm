"""The fresh usage limits of T3's Claude agents, which have no status line, written where the
status line writes them: cache/rate-limits and rate-limits-<account>. T3 logs every
rate_limit_event with its time and provider instance, and that costs no turn. T3's own figure
(server.getConfig, t3 usage limits) can be hours old. Run by cc-account's acct_t3_limits:
t3_limits.py <T3 userdata> <~/.claude> <account>=<folder>...
Keeps figures, times and session ids only, never text of a message"""
import fcntl
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t3_accounts import instances  # noqa: E402

MOST = 8 << 20  # of one log at a time; a turn writes far less between two readings
FIRST = 86400  # logs older than this are not opened at the first reading
KEEP = 7*86400
WINDOWS = ('five_hour', 'seven_day')
HEAD = re.compile(rb'\[([^\]]+)\] NTIVE: \{"provider":"claudeAgent",.*?"providerSessionId":'
                  rb'"(provider-session:provider-instance:([^:"]+):[^"]*)"')
KIND = re.compile(rb'"payload":\{(?:"truncated":true,)?"type":"(\w+)"')


def figures(info):
    """[5h %, its reset, week %, its reset], None for what the event does not say"""
    found = [None] * 4
    for i, name in enumerate(WINDOWS):
        w = (info.get('unifiedWindows') or {}).get(name) or {}
        if type(w.get('utilization')) in (int, float) and type(w.get('resetsAt')) is int:
            found[2*i:2*i + 2] = int(w['utilization']*100 + 0.5 + 1e-9), w['resetsAt']
        elif (info.get('status') == 'rejected' and info.get('rateLimitType') == name
                and type(info.get('resetsAt')) is int):
            found[2*i:2*i + 2] = 100, info['resetsAt']
    return found


def scan(data, sessions):
    for line in data.splitlines():
        kind = KIND.search(line)
        if not kind or kind[1] not in (b'rate_limit_event', b'assistant'):
            continue
        head = HEAD.match(line)
        if not head:
            continue
        try:
            at = datetime.fromisoformat(head[1].decode().replace('Z', '+00:00')).timestamp()
            sid = head[2].decode()
            if kind[1] == b'assistant':
                # Claude Code's own words for an error, not a response
                if b'"model":"<synthetic>"' not in line and sid in sessions:
                    sessions[sid]['reply'] = max(at, sessions[sid]['reply'])
                continue
            event = json.loads(line[line.index(b'{'):])['event']
            found = figures(event['payload']['rate_limit_info'])
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if event.get('direction') == 'incoming' and any(x is not None for x in found):
            if at >= sessions.get(sid, {}).get('at', 0):
                sessions[sid] = {'instance': head[3].decode(), 'at': at, 'reply': at,
                                 'figures': found}


def read(folder, state, now):
    """What was added to each log since last time. By inode, so a rotated log is finished"""
    before, files = state.get('files'), {}
    for path in sorted(folder.glob('events.*.log*'), key=lambda p: p.stat().st_mtime):
        with path.open('rb') as f:
            info = os.fstat(f.fileno())
            key = str(info.st_ino)
            start = (before or {}).get(key, 0)
            if before is None and now - info.st_mtime > FIRST:
                start = info.st_size
            if start > info.st_size:
                start = 0
            start = max(start, info.st_size - MOST)
            f.seek(start)
            data = f.read(info.st_size - start)
            whole = data.rfind(b'\n') + 1
            scan(data[:whole], state['sessions'])
            files[key] = start + whole
    state['files'] = files


def current(path):
    try:
        row = path.read_text().rstrip('\n').split('\t')
        return int(row[0]), (row[1:] + ['-'] * 5)[:5]
    except (OSError, ValueError):
        return 0, ['-'] * 5


def agree(found, row):
    return all(x is None or str(x) == y for x, y in zip(found, row))


def write(path, sessions):
    """The newest reading wins by its own time, never the higher figure: a week reset early
    goes down under the same reset time"""
    if not sessions:
        return
    at, row = was = current(path)
    newest = max(sessions, key=lambda s: s['at'])
    if int(newest['at']) > at:
        at = int(newest['at'])
        row = [y if x is None else str(x) for x, y in zip(newest['figures'], row)] + row[4:]
    # Claude sends an event only when a figure changed, so a later reply without one says
    # the same again. As with the status line, that only renews figures it agrees with
    for s in sessions:
        reset = s['figures'][1]
        if agree(s['figures'], row) and s['reply'] > at and (not reset or reset > s['reply']):
            at = int(s['reply'])
    # the status line takes no lock: whatever it wrote meanwhile is as new
    if (at, row) == was or current(path) != was:
        return
    tmp = path.with_name(f'{path.name}.{os.getpid()}')
    tmp.write_text('\t'.join([str(at), *row]) + '\n')
    tmp.replace(path)


def locked(path):
    f = path.open('a')
    for _ in range(20):
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            time.sleep(0.05)
    sys.exit()


def main(base, home, *accounts):
    base, cache, now = Path(base), Path(home)/'cache', time.time()
    cache.mkdir(parents=True, exist_ok=True)
    homes = dict(a.split('=', 1) for a in accounts)
    held = locked(cache/'t3-limits.lock')  # noqa: F841
    stamp = cache/'t3-limits'
    try:
        state = json.loads(stamp.read_text().split('\n')[1])
        state['sessions'], state['files']
    except (OSError, ValueError, IndexError, KeyError, TypeError):
        state = {'sessions': {}}
    read(base/'logs/provider', state, now)
    state['sessions'] = {k: s for k, s in state['sessions'].items() if now - s['reply'] < KEEP}
    try:
        settings = json.loads((base/'settings.json').read_text())
    except (OSError, ValueError):
        settings = {}
    names = instances({'settings': settings}, homes)
    for name, folder in homes.items():
        suffix = '' if folder == str(home) else f'-{name}'
        write(cache/f'rate-limits{suffix}',
              [s for s in state['sessions'].values() if names.get(s['instance']) == name])
    tmp = stamp.with_name(f'{stamp.name}.{os.getpid()}')
    tmp.write_text(f'{int(now)}\n{json.dumps(state)}\n')
    # what was logged while this ran is newer than the stamp, so it is read next time
    os.utime(tmp, (now, now))
    tmp.replace(stamp)


if __name__ == '__main__':
    main(*sys.argv[1:])
