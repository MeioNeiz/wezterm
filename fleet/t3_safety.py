"""May T3 be given a message for this thread? The rules of cc-t3's refuse_held and
refuse_cold, for a client that holds the thread open instead of running once per message."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

CACHE_TTL = 3600  # wezterm.lua's CACHE_TTL
BUSY = ('preparing', 'queued', 'starting', 'running', 'waiting')


class Refused(Exception):
    """kind: held, hold, transfer or cold. Only cold may be overridden, and by the owner"""

    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False
    return True


def records(directory):
    for path in Path(directory).glob('*.json'):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            yield path, record


def processes():
    try:
        out = subprocess.run(['ps', '-axo', 'pid=,tty=,command='], capture_output=True,
                             text=True, timeout=10, errors='replace').stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.split(None, 2) for line in out.splitlines() if len(line.split(None, 2)) == 3]


def holder(sid, home=None):
    """The pid of a terminal that has this native session open, T3's own process aside"""
    home = Path(home or Path.home())
    sessions = home/'.claude/sessions'
    for _, r in records(sessions):
        if r.get('sessionId') == sid and r.get('entrypoint') != 't3-code' and alive(r.get('pid')):
            return r['pid']
    for _, r in records(home/'.codex/fleet/live'):
        if r.get('sessionId') == sid and alive(r.get('pid')):
            return r['pid']
    # One still loading is only a command line. Once registered, that line may be stale
    resume = re.compile(r'(--resume[ =]|\bresume )' + re.escape(sid))
    for pid, tty, command in processes():
        if tty.startswith('?') or not resume.search(command):
            continue
        if not re.match(r'(\S*/)?(claude|codex|node)(\s|$)', command):
            continue
        try:
            other = json.loads((sessions/f'{pid}.json').read_text()).get('sessionId')
        except (OSError, ValueError):
            other = None
        if other in (None, sid):
            return int(pid)
    return None


def recorded(sid, home=None):
    """When the prompt cache goes cold as its statusLine saw it, an epoch, or 0"""
    try:
        path = Path(home or Path.home())/'.claude/cache/context'/sid
        return int(path.read_text().split('\t')[3])
    except (OSError, ValueError, IndexError):
        return 0


def warm_until(sid, ran, home=None):
    """Epoch, or 0 when nothing says. Terminal turns never reach T3 and T3's have no
    statusLine, so the later of the two counts. cc-account's cache_until_t3 in bash"""
    return max(int(ran) + CACHE_TTL if ran else 0, recorded(sid, home))


def check(sid, driver, state, ran, home=None, allow_cold=False):
    """Raises Refused. `state` is the newest run's status, `ran` when it ended, an epoch"""
    if not sid:
        return
    home = Path(home or Path.home())
    if (home/'.claude/fleet/hold'/sid).exists():
        raise Refused('hold', 'this session is on hold')
    if (home/'.codex/fleet/transfers'/sid).exists():
        raise Refused('transfer', 'this session has been handed over')
    pid = holder(sid, home)
    if pid:
        raise Refused('held', f'open in a terminal (pid {pid}): talk to it there or close it')
    if allow_cold or driver != 'claudeAgent' or state in BUSY:
        return
    until = warm_until(sid, ran, home)
    if until and time.time() >= until:
        raise Refused('cold', 'cold: a message pays for its whole context again')


if __name__ == '__main__':
    # t3_safety.py holder SID, for cc-t3
    if len(sys.argv) != 3 or sys.argv[1] != 'holder':
        sys.exit(2)
    print(holder(sys.argv[2]) or '')
