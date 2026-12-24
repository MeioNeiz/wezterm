"""/usage: how much of each account's limits is used. A part of t3_ui.App.

Nothing is sent: no turn, no tokens. T3's own figures are from when it last asked the provider,
hours ago at times, and only it has the week of a single model. Newer ones for the rest are in
cache/rate-limits*, which status lines and t3_limits.py write, and in Codex's session files. So
each window has the newest there is, and says how old when that is not now."""
import heapq
import json
import time
from datetime import datetime
from pathlib import Path

from t3_accounts import CODEX, instances, out
from t3_limits import current
from t3_view import (
    BOLD, DIM, FAINT, GREEN, MAUVE, RED, RESET, RULE, TEXT, YELLOW, age, clean, clip, epoch, fit,
    width)

# Brings the files up to date from T3's logs, then the accounts there are
FILES = r'''source "$HOME/.claude/bin/cc-account" --lib && acct_load || exit 1
acct_t3_limits
for name in $ACCT_NAMES; do k="acct_dir_$name"; printf '%s\t%s\n' "$name" "${!k}"; done'''
OLD = 600  # s after which a figure says its age
AGAIN = 60  # s between looks while it is open
TAIL, LOGS = 1 << 20, 4  # of a Codex session, and how many of the newest
HOURS = 300  # minutes


def named(window):
    minutes, label = window.get('windowDurationMins'), clean(window.get('label') or '')
    if minutes == HOURS:
        return '5 hours'
    if minutes == 7 * 1440:
        return 'week' if label in ('', 'Weekly') else f'week, {label}'
    return label or 'limit'


def from_t3(provider):
    limits = provider.get('usageLimits') or {}
    return {w['id']: dict(name=named(w), used=w['usedPercent'], reset=epoch(w.get('resetsAt')),
                          at=epoch(limits.get('checkedAt')))
            for w in limits.get('windows') or [] if type(w.get('usedPercent')) in (int, float)}


def from_file(path):
    """What a status line or t3_limits.py wrote"""
    at, row = current(path)
    return {kind: dict(name=name, used=int(row[i]), reset=int(row[i + 1]), at=at)
            for i, kind, name in ((0, 'five_hour', '5 hours'), (2, 'seven_day', 'week'))
            if at and row[i].isdigit() and row[i + 1].isdigit()}


def from_codex(home):
    """The last answer in its newest sessions has them, all or none: a plan may have one window"""
    found, seen = {}, 0
    days = sorted((home/'sessions').glob('[0-9]*/[0-9]*/[0-9]*'), reverse=True)[:7]
    logs = [(p.stat().st_mtime, p) for day in days for p in day.glob('*.jsonl')]
    for _, path in heapq.nlargest(LOGS, logs):
        with path.open('rb') as f:
            f.seek(max(0, path.stat().st_size - TAIL))
            lines = f.read().splitlines()
        for line in reversed(lines):
            if b'"rate_limits":{' not in line:
                continue
            try:
                row = json.loads(line)
                limits, at = row['payload']['rate_limits'], epoch(row['timestamp'])
                if limits.get('limit_id') not in (None, CODEX):  # a single model's
                    continue
                read = {kind: dict(name=named(dict(windowDurationMins=w['window_minutes'])),
                                   used=w['used_percent'], reset=w['resets_at'], at=at)
                        for kind in ('primary', 'secondary') if (w := limits.get(kind))}
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if read and at > seen:
                found, seen = read, at
            break
    return found


def newest(*sources):
    found = {}
    for windows in sources:
        for kind, w in windows.items():
            if kind not in found or w['at'] > found[kind]['at']:
                found[kind] = w
    return found


def quietly(read, *a):
    try:
        return read(*a)
    except OSError:
        return {}


def gather(config, homes):
    """[(account, its windows)]"""
    claude, rows, only = Path.home()/'.claude', {}, 'Claude'
    names = instances(config, homes or {'': str(claude)})
    settings = (config.get('settings') or {}).get('providerInstances') or {}
    for p in config.get('providers') or []:
        key, got = p['instanceId'], from_t3(p) if p.get('enabled') else {}
        whose, shown = names.get(key), clean(p.get('displayName') or p['instanceId'])
        if whose == CODEX and ((settings.get(key) or {}).get('config') or {}).get('homePath'):
            whose = None  # another login than the one in ~/.codex
        if whose == '':  # no accounts here: this is the one whose figures the file has
            only = shown
        if got:
            name = whose or (shown if shown not in rows else f'{shown} ({clean(key)})')
            rows[name] = newest(rows.get(name, {}), got)
    for name, home in (homes or {only: str(claude)}).items():
        # As acct_suffix has it
        suffix = '' if home == str(claude) or name == 'default' else f'-{name}'
        rows[name] = newest(rows.get(name, {}),
                            quietly(from_file, claude/f'cache/rate-limits{suffix}'))
    rows[CODEX] = newest(rows.get(CODEX, {}), quietly(from_codex, Path.home()/'.codex'))
    order = {'five_hour': 0, 'primary': 0, 'secondary': 1, 'seven_day': 1}
    return [(name, sorted(w.items(), key=lambda x: order.get(x[0], 2)))
            for name, w in rows.items() if w]


def when(at):
    then, now = datetime.fromtimestamp(at), datetime.now()
    far = abs((then.date() - now.date()).days)
    return f'{then:%H:%M}' if not far else f'{then:%a %H:%M}' if far < 7 else f'{then:%-d %b %H:%M}'


def bar(used, size):
    full = min(size, max(int(used > 0), round(used * size / 100)))
    colour = RED if used >= 90 else YELLOW if used >= 70 else GREEN
    return f'{colour}{"█" * full}{RULE}{"░" * (size - full)}{RESET}'


class Usage:
    def setup_usage(self):
        self.usage, self.usage_rows, self.usage_looking = None, None, False

    def open_usage(self):
        self.usage = dict(top=0, most=0, asked=self.asked_id(), at=0, failed='')
        self.mind_usage(time.monotonic())

    def asked_id(self):
        ask = self.ask() if self.thread and self.thread.loaded else None
        return ask and ask[0]['id']

    def mind_usage(self, now):
        if not self.usage:
            return
        if self.asked_id() not in (None, self.usage['asked']):  # a new question is not hidden
            self.usage, self.box_height, self.dirty = None, 0, True
        elif not self.usage_looking and (not self.usage['at'] or now - self.usage['at'] > AGAIN):
            self.usage_looking, self.usage['at'] = True, now
            self.apart(self.look_at_usage, self.usage_seen)

    def look_at_usage(self):
        if self.demo:
            return []
        homes = dict(line.split('\t', 1) for line in
                     (out('bash', '-c', FILES) or '').splitlines() if '\t' in line)
        return gather(self.client.call('server.getConfig', {}), homes)

    def usage_seen(self, result):
        self.usage_looking, self.dirty = False, True
        failed = isinstance(result, Exception)
        if not failed:
            self.usage_rows = result
        if self.usage:
            self.usage['failed'] = self.named(result) if failed else ''

    def usage_key(self, kind, value):
        """False for a key that is not its own: that ends it and goes where it always goes"""
        u = self.usage
        if not u:
            return False
        step = 3 * value if kind == 'wheel' else \
            {'up': -1, 'down': 1, 'pgup': -10, 'pgdn': 10}.get(value) if kind == 'key' else None
        if step is not None:
            u['top'] = max(0, min(u['top'] + step, u['most']))
            return bool(u['most']) or kind != 'wheel'
        if (kind, value) == ('key', 'enter') and self.repeats:  # the one that opened it, held
            return True
        self.usage, self.box_height, self.dirty = None, 0, True
        return kind == 'key' and value in ('esc', 'c-c', 'enter')

    def usage_panel(self, w, h):
        u, now = self.usage, time.time()
        rows = []
        mine = self.accounts.of(self.running_in()[0])
        for name, windows in sorted(
                self.usage_rows or [], key=lambda r: (r[0] != mine, r[0] == CODEX)):
            rows.append(f' {BOLD}{TEXT}{fit(name, max(w - 16, 1))}{RESET}'
                        f'{DIM}{" · this thread" if name == mine else ""}{RESET}')
            rows += [self.usage_line(x, w, now) for _, x in windows]
        if not rows:
            rows = [f' {DIM}{"Nothing known yet" if self.usage_rows == [] else "Looking…"}{RESET}'
                    ] * (not u['failed'])
        if u['failed']:
            rows.insert(0, f' {YELLOW}{fit("Not up to date: " + clean(u["failed"]), w - 2)}{RESET}')
        room = max(1, h - 11)
        u['most'] = max(0, len(rows) - room)
        top = u['top'] = min(u['top'], u['most'])
        hint = 'esc closes' + ' · up and down for the rest' * bool(u['most'])
        return [f' {BOLD}{MAUVE}Usage{RESET}  {DIM}{fit(hint, max(w - 9, 1))}{RESET}',
                *rows[top:top + room]]

    def usage_line(self, x, w, now):
        over = x['reset'] and x['reset'] <= now
        # Its last figure was for a window that is gone
        used = 0 if over else x['used']
        percent = '  –' if over else f'{int(used):>3}%'
        about = f'was reset {when(x["reset"])}, nothing newer known' if over else \
            f'resets {when(x["reset"])}' if x['reset'] else ''
        if not over and now - x['at'] > OLD:
            about += ' · ' * bool(about) + (f'seen {age(x["at"])} ago' if x['at'] else 'age unknown')
        size = max(8, min(24, w - 57))
        name = fit(x['name'], 13)
        return clip(f'   {TEXT}{name}{" " * (14 - width(name))}{bar(used, size)} '
                    f'{TEXT}{percent:<4}{RESET}  {DIM}{about}{RESET}', w)
