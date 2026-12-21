"""Local operating thresholds. These are provisional, never model limits."""
from pathlib import Path
import json
import time
from uuid import UUID


def role(cwd, sid):
    for parent in (Path(cwd), *Path(cwd).parents):
        path = parent/'docs/notes/.fleet-coordinator.json'
        if path.is_file():
            try:
                ledger = json.loads(path.read_text())
                leader = ledger['leader']
                if (not isinstance(leader,str) or str(UUID(leader)) != leader
                        or ledger.get('root', str(parent)) != str(parent)):
                    return 'unknown'
                return 'coordinator' if leader == sid else 'worker'
            except (OSError, KeyError, TypeError, ValueError):
                return 'unknown'
    return 'worker'


def thresholds(provider, model, role):
    """Ordered percentages for checkpoint, handover and urgent warning."""
    if role == 'unknown':
        role = 'coordinator'  # reserve space without claiming ownership
    lead = role == 'coordinator'
    default = (40, 55, 70) if lead else (45, 60, 75)
    if provider == 'codex' and model in ('gpt-6.3-astra', 'gpt-6.2-astra'):
        default = (45, 60, 80) if lead else (55, 70, 85)
    elif provider == 'claude' and model.startswith(('claude-opus-', 'claude-sonnet-')):
        default = (45, 60, 75) if lead else (55, 70, 85)
    path = Path.home()/'.claude/fleet/context-budgets.tsv'
    try:
        for line in path.read_text().splitlines():
            fields = line.split('\t')
            if len(fields) == 6 and fields[:3] == [provider, model, role]:
                a, b, c = map(int, fields[3:])
                if 10 <= a < b < c <= 90:
                    return a, b, c
    except (ValueError, OSError):
        pass
    return default


def levels(provider, model, owner, window):
    # Cap token exposure for large windows. Always respect smaller windows.
    caps = (120000, 160000, 200000) if owner in ('coordinator','unknown') else (150000, 200000, 250000)
    return [min(cap, (window*p + 99)//100) for p, cap in
            zip(thresholds(provider, model, owner), caps)]


def fresh(r):
    return -5 <= time.time() - (r.get('sample') or 0) <= 300


def visible(r):
    u = r.get('usage')
    if not u or r.get('status') == 'ended':
        return
    if fresh(r) or (r.get('status') == 'idle' and 0 < r.get('sample', 0) <= time.time()):
        return u
