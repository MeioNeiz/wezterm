"""One terminal for the native fleet, T3 conversations and saved workers."""
import argparse
import json
import os
import re
import select
import shutil
import subprocess
import sys
import termios
import time
import tty
from dataclasses import dataclass
from pathlib import Path

import archived
from t3_input import Keys
from t3_view import (BLUE, BOLD, DIM, GREEN, MAUVE, PEACH, RED, RESET, RULE, TEAL,
                     TEXT, USER_BG, YELLOW, age, clean, clip, fit, width, wrap)

BIN = Path.home() / '.claude/bin'
PAGES = ('Live', 'Attention', 'T3', 'Archive')
ASKS = {'asking', 'waiting', 'blocked', 'errored', 'permission', 'question'}
COLOURS = {'idle': GREEN, 'busy': YELLOW, 'working': YELLOW, 'errored': RED,
           'shell': BLUE, 'parked': MAUVE}
ENTER = '\033[?1049h\033[?25l\033[?2004h'
LEAVE = '\033[?2004l\033[?25h\033[0m\033[?1049l'


def plain(s):
    return ' '.join(clean(s).split()).replace('—', '-').replace('–', '-')


@dataclass(frozen=True)
class Row:
    kind: str
    key: str
    sid: str
    name: str
    state: str
    cwd: str
    when: int
    pane: str = ''
    account: str = ''
    detail: str = ''
    rss: int = 0

    @property
    def project(self):
        return Path(self.cwd.split('/.claude/worktrees/')[0]).name or 'Other'

    def matches(self, text):
        terms = ' '.join((self.name, self.project, self.state, self.kind, self.account,
                          self.cwd, self.pane)).casefold()
        return all(word in terms for word in text.casefold().split())


def read(*cmd):
    return subprocess.check_output([BIN / cmd[0], *cmd[1:]], stdin=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=15, text=True)


def memory(pid):
    # Parent process only. Shared pages can count in several rows. No aggregate.
    if pid.isascii() and pid.isdigit():
        try:
            with open('/proc/' + pid + '/status') as f:
                for line in f:
                    if line.startswith('VmRSS:'):
                        return int(line.split()[1]) // 1024
        except (OSError, ValueError, IndexError):
            pass
    return 0


def native():
    rows = []
    for line in read('cc-roster').splitlines():
        parts = line.split('\t')
        if len(parts) != 9:
            raise ValueError('roster format')
        sid, name, state, detail, pane, cwd, pid, stamp, _ = parts
        if not archived.ID.fullmatch(sid) or not pane.isascii() or not pane.isdigit():
            continue
        rows.append(Row('Pane', sid, sid, plain(name), plain(state), plain(cwd),
                        (int(stamp)//1000 if stamp.isdigit() else 0), pane, detail=plain(detail), rss=memory(pid)))
    return rows


def threads():
    data = json.loads(read('cc-t3', 'list', '--json'))
    result = []
    for t in data:
        key = t['thread']
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]*', key):
            continue
        result.append(Row('T3', key, t['sid'] or '', plain(t['name']), plain(t['state']),
                          plain(t['cwd']), int(t['updated_epoch'] or 0),
                          account=plain(t['account'])))
    return result


def saved(rows):
    live = {r.sid for r in rows}, {r.name for r in rows}
    for path in archived.ARCHIVE.glob('*.json'):
        rec = archived.read_record(path)
        if rec['sid'] not in live[0]:
            yield Row('Archive', rec['sid'], rec['sid'], rec['name'],
                      archived.status(rec, live), rec['cwd'], rec['saved'],
                      account=rec['account'])


def demo():
    now = int(time.time())
    for i, (kind, name, state, project) in enumerate([
            ('Pane','meiosim-judge','busy','MeioSimEngine'),
            ('Pane','meiosim-core','waiting','MeioSimEngine'),
            ('T3','Review the workspace','idle','MeioSimEngine'),
            ('Pane','meiosim-page','shell','MeioSimEngine'),
            ('Pane','wezterm-fleet','busy','wezterm'),
            ('T3','Plan the results page','idle','MeioSimEngine'),
            ('Archive','meiosim-data','cold','MeioSimEngine')]):
        yield Row(kind, str(i), str(i), name, state, '~/Projects/' + project,
                  now - 104*i, str(11+i) if kind == 'Pane' else '',
                  'personal' if kind != 'Pane' else '',
                  rss=212 + 9*i if kind == 'Pane' else 0)


FAIL = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError)


class Studio:
    def __init__(self, example=False):
        self.example = example
        self.data = []
        self.page = self.pos = 0
        self.query = self.notice = ''
        self.edit = False
        self.by_memory = False
        self.cached_archive = None

    def load(self):
        before = self.selected()
        self.notice = ''
        self.cached_archive = None
        self.data = []
        if self.example:
            self.data = list(demo())
            self.notice = 'Demo only'
        else:
            try:
                live = native()
                self.data = list(live)
            except FAIL:
                self.notice = 'Roster unavailable. Press r to retry.'
                return
            try:
                ids = {r.sid for r in live}
                self.data.extend(t for t in threads() if t.sid not in ids)
            except FAIL:
                self.notice = 'T3 unavailable'
            if self.page == 3:
                self.archive()
        self.data.sort(key=lambda r: (r.state not in ASKS, -r.when, r.name))
        self.pos = next((i for i,r in enumerate(self.rows())
                         if before and (r.kind,r.key) == (before.kind,before.key)), 0)

    def archive(self):
        if self.example or self.cached_archive is not None:
            return
        self.cached_archive = []
        try:
            self.cached_archive = sorted(saved(self.data), key=lambda r: -r.when)
            self.data.extend(self.cached_archive)
        except FAIL:
            self.notice = 'Could not read archive'

    def rows(self):
        def visible(r):
            return (r.kind != 'Archive', r.state in ASKS and r.kind != 'Archive',
                    r.kind == 'T3', r.kind == 'Archive')[self.page]
        rows = [r for r in self.data if visible(r) and r.matches(self.query)]
        if self.by_memory and self.page < 2:
            rows.sort(key=lambda r: -r.rss)
        return rows

    def selected(self):
        rows = self.rows()
        return rows[self.pos] if 0 <= self.pos < len(rows) else None

    def open(self):
        row = self.selected()
        if not row or self.example:
            return
        if row.kind == 'Archive':
            self.notice = 'cc-restore archived ' + row.sid + ' --dry-run'
            return
        try:
            # Re-read identities at the point of use. A stale selection never targets
            # a new occupant of the same pane, project, name or T3 conversation.
            live = native()
            if row.kind == 'Pane':
                owners = [(r.sid,r.name) for r in live if r.pane == row.pane]
                if owners != [(row.sid,row.name)]:
                    raise ValueError()
                read('wzcli','activate-pane','--pane-id',row.pane)
                self.notice = 'Focused pane ' + row.pane
                return
            current = [t for t in threads() if t.key == row.key]
            if (len(current) != 1 or any(t.sid == row.sid for t in live) or
                    (row.sid,row.cwd,row.account) !=
                    (current[0].sid,current[0].cwd,current[0].account)):
                raise ValueError()
            if not (BIN/'cc-t3-ui').is_file():
                self.notice = 'The synced chat client is unavailable.'
                return
            return row.key
        except FAIL:
            self.notice = 'Session changed or unavailable. Refresh with r.'

    def key(self, kind, key):
        if (kind,key) in (('key','c-c'),('key','c-d')):
            return 'quit'
        if kind == 'paste' or self.edit:
            if kind in ('text','paste'):
                self.query = (self.query + clean(key).replace('\n',' '))[:128]
                self.edit = True
            elif key == 'backspace':
                self.query = self.query[:-1]
            elif key in ('esc','enter'):
                self.edit = False
                if key == 'esc':
                    self.query = ''
            self.pos = 0
            return
        if kind == 'text' and len(key) > 1:
            for c in key:
                result = self.key('text', c)
                if result:
                    return result
            return
        if key == 'q':
            return 'quit'
        if key == 'esc':
            self.query, self.pos = '', 0
        elif key == '/':
            self.edit = True
        elif key == 'm' and self.page < 2:
            self.by_memory = not self.by_memory
            self.pos = 0
        elif key == 'r':
            self.load()
        elif key in ('tab','right','s-tab','left'):
            self.page = (self.page + (1 if key in ('tab','right') else -1)) % len(PAGES)
            self.pos = 0
            if self.page == 3:
                self.archive()
        elif key in ('up','k','down','j'):
            self.pos = max(0,min(len(self.rows())-1,self.pos+(-1 if key in ('up','k') else 1)))
        elif key == 'enter':
            return self.open()


def pad(s, n):
    return clip(s,n) + ' '*max(0,n-width(s))


def frame(app, w, h):
    rows = app.rows()
    item = app.selected()
    title = TEAL + BOLD + ' ◆ Studio ' + RESET + DIM + ' WSL   '
    tabs = '  '.join((BLUE+BOLD if i == app.page else DIM)+s+RESET
                     for i,s in enumerate(PAGES))
    lines = [title+tabs, RULE+'─'*w]
    left = min(53,w//2) if w >= 84 else w
    query = ('/ '+app.query+('▏' if app.edit else '')) if app.query or app.edit else '/ Search'
    sort = 'RAM ↓' if app.by_memory and app.page < 2 else 'Sessions'
    count = sort + '  ' + str(len(rows))
    lines.append(' '+DIM+pad(query,left-width(count)-3)+count)
    status = COLOURS.get(item.state,PEACH) if item else DIM
    info = []
    hint = ''
    if item:
        source = 'WezTerm  ·  Pane '+item.pane if item.pane else item.kind
        hint = {'Pane':'Enter   Focus existing pane', 'T3':'Enter   Open synced chat',
                'Archive':'Enter   Show restore preview command'}[item.kind]
        info = [BLUE+item.project+DIM+'  /  '+source, '',
                TEXT+BOLD+item.name, status+'● '+item.state+DIM+'   '+age(item.when),
                DIM+item.detail, '', DIM+'Working directory']
        info += [TEXT+s for s in wrap(item.cwd, max(6,w-left-5))]
        if item.rss:
            info += ['',DIM+'Process RAM   '+TEXT+str(item.rss)+' MiB'+DIM+'  RSS']
        if item.account:
            info += ['',DIM+'Account   '+TEXT+item.account]
        info += ['',TEAL+hint]
        if item.kind == 'T3':
            info += [DIM+'Ctrl+D   Return here, keep the thread running']
        if item.kind == 'Archive':
            info += [DIM+item.sid]
    page = max(1,(h-6)//2)
    first = max(0,min(app.pos-page//2,len(rows)-page))
    cards = []
    for r in rows[first:first+page]:
        chosen = r is item
        tone = USER_BG if chosen else ''
        dot = COLOURS.get(r.state,PEACH)
        trail = ' #'+r.pane if r.pane else ' '+r.kind
        line = tone+(' '+TEAL+'▸ ' if chosen else '   ')+TEXT
        cards.append(line+pad(fit(r.name,left-len(trail)-5),left-len(trail)-5)+BLUE+trail+'  ')
        meta = dot+'● '+r.state+DIM+'  '+r.project+'  '+age(r.when)
        mem = (str(r.rss)+' MiB  ') if r.rss and left >= 34 else ''
        cards.append(tone+'   '+pad(meta,left-3-len(mem))+DIM+mem)
    if not rows:
        cards.append(DIM+'  No matching sessions')
    for i in range(max(0,h-6)):
        line = pad(cards[i] if i<len(cards) else '',left)
        if left<w:
            line += RESET+RULE+'│  '+(info[i] if i<len(info) else '')
        lines.append(line)
    notice = PEACH+app.notice if app.notice else DIM+hint if left == w else ''
    lines.extend([RULE+'─'*w, notice,
                  DIM+' ↑↓ Move   Tab View   / Find   Enter Open   m RAM   r Refresh   q Quit'])
    return [clip(s,max(0,w-1))+RESET for s in lines[:h]]


def run(app):
    fd = sys.stdin.fileno()
    saved_mode = termios.tcgetattr(fd)
    keys = Keys()
    last = None
    dirty = True
    size = None
    try:
        tty.setraw(fd)
        sys.stdout.write(ENTER)
        while True:
            current = shutil.get_terminal_size()
            if dirty or current != size:
                size = current
                lines = frame(app, *size)
                dirty = False
            if lines != last:
                sys.stdout.write(''.join(f'\033[{n};1H{line}\033[K'
                                         for n,line in enumerate(lines,1)))
                sys.stdout.flush()
                last = lines
            if select.select([fd],[],[],0.12 if keys.buffer else 1)[0]:
                data = os.read(fd,4096)
                if not data:
                    return 'quit'
                events = keys.feed(data)
            else:
                events = keys.flush()
            for event in events:
                dirty = True
                result = app.key(*event)
                if result:
                    return result
    finally:
        termios.tcsetattr(fd,termios.TCSADRAIN,saved_mode)
        sys.stdout.write(LEAVE)
        sys.stdout.flush()


def main():
    arg = argparse.ArgumentParser(prog='cc-studio', description=__doc__)
    arg.add_argument('--demo', action='store_true', help='offline, all actions disabled')
    arg.add_argument('--once', action='store_true', help='one frame, then exit')
    args = arg.parse_args()
    app = Studio(args.demo)
    if args.once:
        app.load()
        print('\n'.join(frame(app,*shutil.get_terminal_size())))
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        arg.error('use a terminal or --once')
    while True:
        app.load()
        thread = run(app)
        if thread == 'quit':
            return
        # Only T3 writes T3 history. No terminal keystrokes are sent to another agent.
        code = subprocess.call([BIN/'cc-t3-ui','--',thread])
        if code:
            print('Chat closed with an error. Press Enter to return.')
            input()


if __name__ == '__main__':
    main()
