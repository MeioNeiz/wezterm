"""Which claude.ai account a T3 thread runs on, and which one a new thread should get.
A thread names a provider instance, its homePath is the folder that logs in, and
cc-account knows whose folder that is and which account a project's folder belongs to"""
import contextlib
import fcntl
import json
import os
import re
import subprocess
import time
from pathlib import Path

from t3_client import T3Error
from t3_view import fold

# Names and folders, then for each folder asked about: its account now, the one the map
# gives it, and when an override that lends it out ends
LIB = r'''source "$HOME/.claude/bin/cc-account" --lib && acct_load || exit 1
for name in $ACCT_NAMES; do k="acct_dir_$name"; printf 'home\t%s\t%s\n' "$name" "${!k}"; done
for dir; do acct_for "$dir"
printf 'dir\t%s\t%s\t%s\t%s\n' "$dir" "$ACCT" "$ACCT_BASE" "$ACCT_UNTIL"; done'''
# As cc-spawn: also for an account chosen by hand
PAUSED = r'''source "$HOME/.claude/bin/cc-account" --lib && acct_load || exit 1
[[ -r $ACCT_LIM_FILE ]] || exit 0
dir=$(cd -P -- "$2" && pwd -P) || exit 1
while read -r a d kind _; do
[[ $kind == no-spawn ]] && acct_covers "$a" "$d" "$1" "$dir" && echo paused
done <"$ACCT_LIM_FILE"
exit 0'''
CC_ACCOUNT = '~/.claude/bin/cc-account'
CODEX = 'codex'


def out(*command):
    """None when it failed"""
    try:
        got = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return got.stdout if got.returncode == 0 else None


def instances(config, homes):
    """{provider instance: account}. An empty homePath is ~/.claude; one set to ~/.claude is
    another keychain entry, so it is nobody's account"""
    found = (config.get('settings') or {}).get('providerInstances') or {}
    found = {'claudeAgent': {'driver': 'claudeAgent'}, 'codex': {'driver': 'codex'}, **found}
    plain, whose = str(Path.home()/'.claude'), {home: name for name, home in homes.items()}
    names = {}
    for key, value in found.items():
        path = (value.get('config') or {}).get('homePath') or ''
        path = os.path.expanduser(path).rstrip('/')
        if value.get('driver') == CODEX:
            names[key] = CODEX
        elif value.get('driver') == 'claudeAgent' and path != plain:
            names[key] = whose.get(path or plain)
    return names


def pins():
    """cc-tint may pin another hue to a session as it paints the pane, and Jacob by hand"""
    stamps = []
    for name in ('session-colours', 'session-colours-auto'):
        try:
            stamps.append(os.stat(Path.home()/'.claude'/name).st_mtime_ns)
        except OSError:
            stamps.append(0)
    return stamps


def colour(sid):
    """The session's own colour as its other surfaces have it, docs/colour.md"""
    got = out(os.path.expanduser('~/.claude/bin/cc-colour'), '--ansi', sid) or ''
    got = got.strip()
    return got if re.fullmatch(r'\x1b\[38;2;\d+;\d+;\d+m', got) else ''


def live_names(but=''):
    """Of the sessions in terminals, and of T3's that are shown. `but` leaves out a session"""
    rows = (out(os.path.expanduser('~/.claude/bin/cc-roster')) or '').splitlines()
    return {fold(row.split('\t')[1]) for row in rows
            if '\t' in row and row.split('\t')[0] != (but or None)}


@contextlib.contextmanager
def naming():
    """cc-spawn's own lock, from reading the names to having the thread. Not for ever: what
    waits here is also what sends messages"""
    path = Path.home()/'.claude/fleet/t3-finish/names'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w') as lock:
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.1)
        yield


def named_colour(name):
    """An agent's, by its name. T3's own have a file each, also once nothing runs them"""
    sid = (out(os.path.expanduser('~/.claude/bin/cc-roster'), '--sid', name) or '').strip()
    if not re.fullmatch(r'[0-9a-f-]{36}', sid):
        sid, newest = '', 0
        for path in (Path.home()/'.claude/fleet/t3-threads').glob('*.json'):
            try:
                at = path.stat().st_mtime
                if at > newest and fold(json.loads(path.read_text()).get('name')) == fold(name):
                    sid, newest = path.stem, at
            except (OSError, ValueError, AttributeError):
                pass
    return colour(sid) if sid else ''


class Accounts:
    """Asked on the worker, read anywhere"""

    def __init__(self, client):
        self.client = client
        self.names, self.homes, self.folders = {}, {}, {}

    def load(self, folders):
        homes, places = {}, {}
        for line in (out('bash', '-c', LIB, 'bash', *folders) or '').splitlines():
            kind, *rest = line.split('\t')
            if kind == 'home' and len(rest) == 2:
                homes[rest[0]] = rest[1]
            elif kind == 'dir' and len(rest) == 4:
                places[rest[0]] = rest[1:]
        self.names = instances(self.client.call('server.getConfig', {}), homes) if homes else {}
        self.homes, self.folders = homes, {**self.folders, **places}

    def of(self, instance):
        """'' while it is not known"""
        return self.names.get(instance) or ''

    def words(self, instance, folder):
        """(what to show, whether it is not the folder's own), as statusline.sh has it"""
        name = self.of(instance)
        if name == CODEX or not name or len(self.homes) < 2:
            return (name if name == CODEX else ''), False
        now, base, until = self.folders.get(folder) or (name, name, '')
        if name == base:
            return name, False
        if name == now and until.isdigit():
            return f'{name} till {time.strftime("%H:%M", time.localtime(int(until)))}', True
        return f'{name}, not {base}', True

    def new(self, folder):
        """The account a session started in this folder gets now, limits and all"""
        return (out(os.path.expanduser(CC_ACCOUNT), 'for', folder) or '').strip()

    def paused(self, account, folder):
        """Whether account-limits holds new sessions there. Not knowing is not a no"""
        if not Path(CC_ACCOUNT).expanduser().exists():
            return False
        got = out('bash', '-c', PAUSED, 'bash', account, folder)
        if got is None:
            raise T3Error('account-limits could not be read')
        return bool(got.strip())

    def instance(self, account, models):
        """The provider that logs in as this account and has something to run"""
        return None if not account or account == CODEX else next((m['instance'] for m in models if self.of(m['instance']) == account), None)
