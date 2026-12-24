"""The lists over the box while it is typed in: / for commands and skills, @ for files, and
ctrl-r, which searches what was sent. A part of t3_ui.App.

The words stay in the box. A list only offers, and enter without a match sends as ever."""
import heapq
import os
import re
import subprocess
import time

from t3_bang import is_shell
from t3_client import T3Error
from t3_images import spelled
from t3_input import Editor, flat
from t3_paste import FOLD, WHOLE
from t3_view import (
    BLUE, BOLD, DIM, FAINT, MAUVE, RESET, TEXT, USER_BG, clean, clip, fit, trim, width)

# (name, what may follow, what it does). Enter runs one that needs no words
OURS = (('new', 'first message', 'a new thread'), ('model', '', "this thread's model"),
        ('effort', '', "this thread's effort"), ('mode', '', "this thread's permission mode"),
        ('rename', 'NAME', 'this thread; alone, T3 writes a name'),
        ('rewind', '', 'back to before an earlier message'),
        ('branch', '', 'a fork: a new thread that knows this talk'),
        ('usage', '', 'the limits of each account, and when they reset'),
        ('id', '', 'the full thread and session ids'), ('mail', 'NAME TEXT', 'message an agent'),
        ('copy', '', 'freeze the screen'), ('help', '', 'keys and commands'),
        ('restart', '', 'this window on the newest version'),
        ('find', 'WORDS', 'text in this talk'),
        ('detach', '', 'leave; the agent keeps running'))
# Taken as a message with anything after them
ALONE = ('id', 'usage', 'copy', 'help', 'detach', 'restart', 'rewind', 'branch')
# What Claude Code and Codex call it. A command or skill of the project with the name goes first
THEIRS = {'clear': 'a new thread, as /new', 'resume': 'the threads, as ctrl-p',
          'diff': 'the changes, as ctrl-t', 'status': 'the ids, as /id',
          'tasks': 'where to see what runs in the background'}
# In the box of a new thread: these go to its settings
SETS = (('project', '', 'where it runs'), ('account', '', 'the login it runs on'),
        ('model', '', 'its model'), ('effort', '', 'its effort'))
# T3's web page draws this one itself
NOT_HERE = ('usage-limits',)
FRESH, MOST = 60, 50


def tracked(folder):
    """The files git knows or could add, [] outside a repository"""
    try:
        got = subprocess.run(['git', '-C', folder, 'ls-files', '-coz', '--exclude-standard'],
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    # One in a merge conflict is listed three times
    return list(dict.fromkeys(os.fsdecode(got.stdout).split('\0')[:-1])) \
        if got.returncode == 0 else []


def closest(paths, word):
    """The best few: a file's own name before its folders, short before long"""
    word = word.lower()

    def rank(path):
        low = path.lower()
        name = low.rsplit('/', 1)[-1]
        return (0 if name == word or low == word else 1 if name.startswith(word) else
                2 if low.startswith(word) else 3 if word in name else 4), len(path), path
    return heapq.nsmallest(MOST, (p for p in paths if word in p.lower()), key=rank)


def mention(path):
    return f'@"{path}"' if re.search(r'\s', path) else '@' + path


class Lists:
    def setup_lists(self):
        self.at_offer, self.shut, self.search, self.listing = 0, None, None, False
        self.lists, self.asking, self.suiting, self.suits_for = {}, set(), (None, []), None
        self.was_offered = []

    # what there is

    def running_in(self):
        """(provider, folder) of the open thread, or of the new one being set up"""
        if self.panel:
            v = self.panel['values']
            return ((v['selection'] or {}).get('instanceId'),
                    v.get('folder') or self.folder(v['project']))
        t = self.thread
        meta = t.thread if t.loaded else self.shell.threads.get(t.id) or t.thread
        chosen = (meta.get('modelSelection') or {}).get('instanceId')
        return chosen, meta.get('worktreePath') or self.folder(meta.get('projectId'))

    def listed(self, key, fetch):
        """What was last found, while newer is looked for. None at first"""
        when, rows = self.lists.get(key, (0, None))
        if time.monotonic() - when > FRESH and key not in self.asking or not when and \
                key not in self.asking:
            self.asking.add(key)

            def done(result):
                self.asking.discard(key)
                failed = isinstance(result, Exception)
                again, found = (False, rows or []) if failed else result
                # T3 may still be asking the agent itself
                self.lists[key] = time.monotonic() - (FRESH - 2) * again, found
                self.suiting, self.dirty = (None, []), True
            self.list_do(fetch, done)
        return rows

    def commands(self):
        instance, folder = self.running_in()

        def fetch():
            got = self.client.call('server.refreshProviders',
                                   {'instanceId': instance, 'cwd': folder})
            p = next((p for p in got.get('providers') or [] if p['instanceId'] == instance), None)
            if not p:
                raise T3Error('T3 does not know the provider')
            here = next((s for s in p.get('workspaceSnapshots') or [] if s['cwd'] == folder), p)
            mark = '$' if p.get('driver') == 'codex' else '/'
            rows = [dict(name=c['name'], hint=(c.get('input') or {}).get('hint') or '',
                         about=c.get('description') or '', put='/' + c['name'])
                    for c in here.get('slashCommands') or [] if c['name'] not in NOT_HERE]
            rows += [dict(name=s['name'], hint='', put=mark + s['name'], skill=True,
                          about=s.get('shortDescription') or s.get('description') or '')
                     for s in here.get('skills') or []
                     if s.get('enabled') and s.get('userInvocable') is not False]
            return bool(here.get('slashCommandsPending')), rows
        theirs = self.listed(('commands', instance, folder), fetch) if instance and folder else []
        rows = [dict(name=n, hint=h, about=a, put='/' + n, ours=True)
                for n, h, a in (SETS if self.panel else OURS)
                if (n != 'mail' or self.mail) and
                (not self.panel or n == 'project' or self.choices(n))]
        names = {r['name'] for r in rows}
        for r in theirs or []:
            if r['name'] not in names:
                names.add(r['name'])
                rows.append(r)
        return rows + [dict(name=n, hint='', about=a, put='/' + n, ours=True)
                       for n, a in THEIRS.items() if n not in names and not self.panel]

    def by_their_name(self, text):
        """True when the box had one of these names and nothing else, and it is done"""
        name = text[1:]
        if text[:1] != '/' or name not in THEIRS or \
                not any(r['name'] == name and r.get('ours') for r in self.commands()):
            return False
        self.editor.set('')
        if name == 'clear':
            self.open_panel('new')
        elif name == 'resume':
            self.open_picker()
        elif name == 'diff':
            self.changes()
        elif name == 'status':
            self.identify()
        else:
            self.say('What runs in the background stands over the box, ctrl-o has each · '
                     'subagents are in ctrl-p', 12)
        return True

    def file_rows(self, word):
        folder = self.running_in()[1]
        paths = self.listed(('files', folder), lambda: (False, tracked(folder))) if folder else []
        return [dict(name=p, hint='', about='', put=mention(p)) for p in closest(paths or [], word)]

    # what is offered for the word being typed

    def typed_in(self):
        """The box a list can open over, if there is one"""
        p = self.panel
        if p:
            return p['text'] if p['kind'] == 'new' and not (
                p['field'] or self.from_folder()) else None
        if self.thread and not (self.recipient or self.focus or self.from_history() or
                                self.from_queue()):
            return self.editor

    def typed_word(self):
        """(/ or @, where it starts, the rest of it up to the cursor)"""
        e = self.typed_in()
        if not e or is_shell(e.text) or e.mode not in ('', 'INSERT') or \
                e.raw[e.at:e.at + 1].strip():
            return None
        # A paste that ends with a line is as good as that line's end
        part = FOLD.sub(lambda m: m[0] if WHOLE[m[0]][-1:].strip() else '\n',
                        e.raw[max(0, e.at - 400):e.at])
        m = re.search(r'(?:\A(/)|(?:\A|(?<=\s))(@))([^\s/@][^\s@]*|)\Z', part)
        start = e.at - len(m[3]) - 1 if m else 0
        return (m[1] or m[2], start, m[3]) if m and (m[2] or not start) else None

    def offering(self):
        part = self.typed_word()
        # Editors compare by identity, so what one box closed the other still opens
        here = part and (self.typed_in(), *part[:2])
        if self.shut != here:
            self.shut = None
        if not part or self.shut:
            return []
        now = *here, part[2], self.running_in()
        if self.suiting[0] != now:
            marked = None
            if self.suits_for != now:
                self.suits_for, self.at_offer = now, 0
            elif self.at_offer < len(self.was_offered):
                marked = self.was_offered[self.at_offer]['put']
            kind, _, word = part
            if kind == '@':
                rows = self.file_rows(word) if word else []
            else:
                low = word.lower()
                rows = sorted((r for r in self.commands() if low in r['name'].lower()),
                              key=lambda r: (r['name'].lower() != low,
                                             not r['name'].lower().startswith(low)))
            self.suiting, self.was_offered = (now, rows), rows
            # More have come in. Enter still runs the one that was marked
            self.at_offer = next((i for i, r in enumerate(rows) if r['put'] == marked), 0)
        self.at_offer = max(0, min(self.at_offer, len(self.suiting[1]) - 1))
        return self.suiting[1]

    def list_key(self, kind, key):
        """True when it was the list's"""
        if kind != 'key' or key not in ('up', 'down', 'tab', 'enter', 'esc'):
            return False
        rows = self.offering()
        if not rows:
            return False
        e, sign, start, word, _ = self.suiting[0]
        if key in ('up', 'down'):
            self.at_offer = (self.at_offer + (1 if key == 'down' else -1)) % len(rows)
        elif key == 'esc':
            self.shut = e, sign, start
            # Vim's too, or the command typed next would be text
            return not e.mode
        else:
            row = rows[self.at_offer]
            whole = sign == '/' and row['name'] == word and row['put'][0] == '/' and word != 'mail'
            if self.panel and row.get('ours'):
                e.run = None
                e._splice(start, e.at, '')
                self.enter_field(row['name'])
                return True
            # Never with a draft behind it, which would go to the agent
            behind = e.raw[e.at:].strip()
            if key == 'enter' and whole:
                if behind and row['name'] in ALONE:
                    self.say(f'Not sent: /{word} has other text behind it')
                    return True
                return False
            # Nor is a thread started on half a word
            run = key == 'enter' and sign == '/' and not row['hint'] and \
                not row.get('skill') and not behind and not self.panel
            # Undone in one step, like a paste
            e.run = None
            e._splice(start, e.at, row['put'] + ' ' * (not run))
            e.run = None
            if run:
                self.submit()
        return True

    def offer_rows(self, w, h):
        rows = self.offering()
        room = max(1, min(h // 3, 7))
        start = max(0, self.at_offer - room + 1)
        shown = rows[start:start + room]
        column = min(max([width(r['name']) + 1 for r in shown], default=0), max(12, w * 2 // 5)) \
            if any(r['about'] or r['hint'] for r in shown) else w - 4
        out = []
        for i, r in enumerate(shown, start):
            name = fit(r['name'] if r['put'][0] == '@' else r['put'], column)
            about = ' · '.join(filter(None, (
                clean(r['hint']), ' '.join(clean(r['about']).split()))))
            out.append(f' {USER_BG + BLUE + "❯" if i == self.at_offer else " "} {TEXT}{name}'
                       f'{" " * (column - width(name))}'
                       f'{DIM}{"  " + fit(about, w - column - 6) if about and w > column + 8 else ""}'
                       f'{RESET}')
        return out

    def panel_offers(self, panel, w, h, box):
        """The list under the new thread's settings, or instead of them when it is short"""
        if not self.offering():
            return panel
        self.listing = True
        room = max(1, h - 5 - box)
        return (panel + self.offer_rows(w, min(h, 3 * room)))[-room:]

    def offer_words(self):
        if self.suiting[0][1] == '@' or self.panel:
            return '↑ ↓ choose · enter or tab puts it in · esc closes'
        return '↑ ↓ choose · enter runs it · tab puts it in · esc closes'

    # ctrl-r

    def found(self):
        """Newest first, each once"""
        words = self.search['filter'].text.casefold().split()
        return [t for t in dict.fromkeys(reversed(self.search['texts']))
                if all(word in t.casefold() for word in words)]

    def start_search(self):
        texts = self.earlier()
        if texts:
            self.search = dict(filter=Editor(), at=0, texts=texts)
        else:
            self.say('Nothing was sent here yet')

    def search_key(self, kind, key):
        s, rows = self.search, self.found()
        if kind in ('text', 'paste'):
            s['filter'].insert(flat(key))
            s['at'] = 0
        elif kind == 'wheel' or key in ('up', 'down', 'c-r', 'pgup', 'pgdn'):
            step = {'up': -1, 'down': 1, 'c-r': 1, 'pgup': -10, 'pgdn': 10}.get(key, key)
            s['at'] = max(0, min(s['at'] + step, len(rows) - 1))
        elif key in ('esc', 'c-c'):
            self.search = None
        elif key in ('enter', 'tab'):
            self.search = None
            if rows:
                if self.editor.text.strip() and not self.from_history():
                    self.clear(self.editor.text)
                self.lay_by()
                self.editor.set(self.with_images(rows[min(s['at'], len(rows) - 1)]))
        elif kind == 'key':
            s['filter'].key(key)
            s['at'] = 0

    def search_rows(self, w, h):
        s, rows = self.search, self.found()
        room = max(1, min(h // 2, 10))
        s['at'] = max(0, min(s['at'], len(rows) - 1))
        start = max(0, s['at'] - room + 1)
        out = [clip(f' {BOLD}{MAUVE}Sent here{RESET}  {DIM}'
                    f'↑ ↓ choose · enter puts it in the box · esc back{RESET}', w)]
        for i, text in enumerate(rows[start:start + room], start):
            line = ' '.join(clean(spelled(text)).split())
            out.append(f' {USER_BG + BLUE + "❯" if i == s["at"] else " "} {TEXT}{trim(line, w - 4)}'
                       f'{RESET}')
        return out if rows else out + [f' {DIM}No matches{RESET}']

    def search_box(self, w):
        e, lead = self.search['filter'], ' Search '
        text, start, room = flat(e.text), 0, max(1, w - width(lead) - 1)
        while width(text[start:e.at]) >= room:
            start += 1
        return ([f'{MAUVE}{lead}{RESET}{fit(text[start:], room)}'
                 f'{FAINT}{"" if text else fit("type words of it", room)}{RESET}'],
                (0, width(lead + text[start:e.at])))
