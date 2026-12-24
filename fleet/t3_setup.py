"""Starting T3 threads and changing what one runs on: /new, /model, /effort, /mode and
shift-tab. A part of t3_ui.App, which draws the panel over its composer."""
import contextlib
import itertools
import json
import re
import time
from pathlib import Path

import t3_safety
from t3_accounts import CODEX, live_names, naming
from t3_client import INTERACTION, RUNTIME, T3Error, Uncertain, new_id, wait_until
from t3_images import MARK
from t3_input import Editor, flat
from t3_paste import follow
from t3_vim import editor
from t3_view import (ACTIVE, BLUE, BOLD, DIM, FAINT, MAUVE, RESET, TEXT, USER_BG, Thread, clean,
                     fit, fold, width, wrap)

EFFORTS = ('effort', 'reasoningEffort')
FIELDS = ('project', 'account', 'model', 'effort')
# Jacob's choice: as his native chats run
ACCESS = 'full-access'
SURE = .6  # s before a second press counts: a key held down first repeats after some .5
COMMANDS = ('new', 'model', 'effort', 'mode', 'rename')


def option_values(selection):
    return {o['id']: o['value'] for o in (selection or {}).get('options') or []}


def effort(selection):
    """What was chosen, or None: a default is the model's to know"""
    values = option_values(selection)
    return next((values[k] for k in EFFORTS if values.get(k)), None)


def effort_option(model):
    return next((o for o in model['options'] if o['id'] in EFFORTS and o['values']), None)


def label(model):
    return clean(model['name']).removeprefix('Claude ')


def same(model, selection):
    return selection and (model['instance'], model['model']) == \
        (selection.get('instanceId'), selection.get('model'))


def carried(selection, model):
    """The options this model has too. One left out would silently go back to its default,
    and effort has another name for each provider"""
    old, out = option_values(selection), {}
    for o in model['options']:
        for name in EFFORTS if o['id'] in EFFORTS else (o['id'],):
            value = old.get(name)
            if value in o['values'] if o['values'] else isinstance(value, bool):
                out[o['id']] = value
    return out


def matching(rows, words):
    """An exact name alone, else every row that has all the words"""
    exact = [r for r in rows if fold(words) in map(fold, r['names'])]
    return exact or [r for r in rows if all(
        word in ' '.join(r['names']).casefold() for word in words.casefold().split())]


def is_command(text):
    """/compact or /deploy it, not /home/x. One is only a command at the start of a turn"""
    return bool(re.match(r'/[\w:.-]+(\s|$)', text.strip()))


def title_of(text):
    """A thread's name from its first message, till T3 has written a better one"""
    line = next((' '.join(x.split()) for x in clean(text, raw=True).splitlines() if x.strip()), '')
    if len(line) > 50:
        cut = line.rfind(' ', 0, 51)
        line = line[:cut if cut > 20 else 50].rstrip(' ,;:')
    return line or time.strftime('New thread %H:%M')


class NoProvider(T3Error):
    """T3 cannot run what the folder asks for. Enter once more takes what it has"""


class Setup:
    def setup(self):
        self.unsent = ''  # typed in the panel and left there with esc
        self.words = None  # the file with that, and with what is in the panel
        self.catalog, self.panel, self.starting = [], None, None
        self.changing = self.moving = None
        self.warned = None  # (thread, its cold session) that a move back was said to reload
        self.later, self.later_at = {}, 0

    # choices

    def offers(self, selection):
        """On the worker. A T3 that has just started is still finding its providers"""
        got = []

        def ask():
            got[:] = self.client.models()
            return any(same(m, selection) for m in got) if selection else got
        wait_until(ask, 3, 0.3)
        return got

    def with_models(self, then):
        selection = self.settings()['selection']

        def done(result):
            if isinstance(result, Exception):
                self.say(f'no list of models: {result}', 12)
                return
            self.catalog = result
            then()

        def run():
            got = self.offers(selection)
            self.know_accounts()
            return got
        self.do(run, done)

    # accounts

    def folder(self, project):
        return (self.shell.projects.get(project) or {}).get('workspaceRoot') or ''

    def know_accounts(self):
        """On the worker. Never a reason for anything else to fail"""
        try:
            self.accounts.load(sorted(filter(None, map(self.folder, list(self.shell.projects)))))
        except T3Error:
            pass

    def on_account(self, selection, models, account):
        """The same model where that account logs in. Codex has no such choice"""
        old = next((m for m in models if same(m, selection)), None)
        there = self.accounts.instance(account, models)
        if not there or not selection or old and old['driver'] != 'claudeAgent' or \
                self.accounts.of(selection['instanceId']) in (account, CODEX):
            return selection
        mine = [m for m in models if m['instance'] == there]
        model = next((m for m in mine if m['model'] == selection['model']), mine[0])
        return self.client.selection(there, model['model'], **carried(selection, model))

    def missing(self, selection, models, account):
        """What to say when the folder's account has no provider, and Claude is to run"""
        model = next((m for m in models if same(m, selection)), None)
        if model and model['driver'] == 'claudeAgent' and account and account != CODEX and \
                self.accounts.names and not self.accounts.instance(account, models):
            return f'T3 has no provider for {account}, which this folder is on'
        return ''

    def settled(self):
        """Whether the account in the panel is the one it will start on"""
        p = self.panel
        if not p or p['kind'] != 'new' or p['settled'] or p['picked']:
            return True
        chosen = (p['values']['selection'] or {}).get('instanceId')
        return self.accounts.of(chosen) == CODEX

    def native_account(self, project):
        """The panel starts on what a terminal session would get in that folder"""
        p, folder = self.panel, self.folder(project)

        def done(account):
            if self.panel is not p or p['picked'] or p['values']['project'] != project or \
                    isinstance(account, Exception) or not account:
                return
            values = p['values']
            values['selection'] = self.on_account(values['selection'], self.catalog, account)
            p['settled'] = bool(self.catalog)
            p['missing'] = self.missing(values['selection'], self.catalog, account)
            if p['missing']:
                self.say(p['missing'], 12)
        self.do(lambda: self.accounts.new(folder) if folder else '', done)

    def chosen(self, selection):
        return next((m for m in self.catalog if same(m, selection)), None)

    def settings(self):
        """What the panel's lists are about: the new thread's, or the open one's"""
        if self.panel and self.panel['kind'] == 'new':
            return self.panel['values']
        t = self.thread.thread
        return dict(project=t.get('projectId'), selection=t.get('modelSelection'),
                    runtime=t.get('runtimeMode'))

    def choices(self, field):
        now = self.settings()
        if field == 'project':
            return [dict(value=p['id'], text=clean(p['title']), here=p['id'] == now['project'],
                         note=clean(p.get('workspaceRoot')), names=[p['title']])
                    for p in self.shell.projects.values() if not p.get('archivedAt')]
        chosen = (now['selection'] or {}).get('instanceId')
        if field == 'account':
            names = [n for n in self.accounts.homes if self.accounts.instance(n, self.catalog)]
            return [dict(value=n, text=n, note='', names=[n],
                         here=n == self.accounts.of(chosen) and self.settled())
                    for n in names] if len(names) > 1 and \
                self.accounts.of(chosen) in names else []
        if field == 'model':
            # In a new thread the account is a choice of its own, so no model is there twice
            mine = self.accounts.of(chosen)
            new = self.panel and self.panel['kind'] == 'new'
            claude = chosen if mine and mine != CODEX else \
                self.accounts.instance((self.panel or {}).get('account'), self.catalog)
            rows = [m for m in self.catalog if not new or not claude or
                    m['driver'] != 'claudeAgent' or m['instance'] == claude]
            return [dict(value=m, text=label(m), here=same(m, now['selection']),
                         note=' · '.join(dict.fromkeys(filter(None, (
                             clean(m['provider']),
                             self.accounts.of(m['instance']) if self.settled() else '')))),
                         names=[label(m), m['name'], m['model'], m['provider'],
                                self.accounts.of(m['instance'])])
                    for m in rows]
        if field == 'mode':
            return [dict(value=v, text=v, here=v == now['runtime'], note='', names=[v])
                    for v in RUNTIME]
        model = self.chosen(now['selection'])
        option = model and effort_option(model)
        value = effort(now['selection']) or (option or {}).get('default')
        return [dict(value=v, text=v, here=v == value, names=[v],
                     note='default' if v == option['default'] else '')
                for v in (option['values'] if option else [])]

    def shown(self):
        p = self.panel
        rows = self.choices(p['field'])
        return matching(rows, p['filter'].text) if p['filter'].text.strip() else rows

    # the panel

    def open_panel(self, kind, text='', words=''):
        if self.starting and self.starting['state'] != 'failed':
            self.say('The last one is still starting')
            return
        self.moving = None
        back = ''
        if kind == 'new' and not text and not self.unsent:
            self.unsent = self.take_words()
        if kind == 'new' and not text and self.unsent:
            # What is typed next may be a new message, so not on the same line
            text, self.unsent = self.unsent + '\n', ''
            back = text
        follow(self.cache_folder()/'pastes')
        self.panel = dict(kind=kind, text=editor(text), field=None, filter=Editor(words), at=0,
                          picked=False, settled=False, account=None, back=back, missing='')
        was, self.picker = self.picker, False
        if kind == 'new':
            if not self.shell.projects:
                self.panel, self.picker, self.unsent = None, was, back[:-1]
                self.say('T3 has no projects yet: t3 project add FOLDER')
                return
            # One still loading is in the list already
            source = self.thread.thread if self.thread and self.thread.loaded else \
                self.shell.threads.get(self.thread and self.thread.id) or \
                next(iter(self.shell.rows()), {})
            project = source.get('projectId')
            if project not in self.shell.projects:
                project = next(iter(self.shell.projects))
            self.panel['values'] = dict(project=project, selection=source.get('modelSelection'),
                                        runtime=ACCESS)
            self.with_models(self.offered)
            self.native_account(project)
        else:
            self.enter_field(kind, words)
            if kind != 'mode':
                self.with_models(lambda: self.panel and self.panel['kind'] == kind and
                                 self.enter_field(kind, self.panel['filter'].text))

    def open_new(self, values, catalog, text=''):
        """The same panel with everything settled, t3_new.py. A `text` starts at once"""
        self.catalog, self.picker, self.fresh = catalog, False, True
        follow(self.cache_folder()/'pastes')
        self.panel = dict(kind='new', text=editor(text), field=None, filter=Editor(), at=0,
                          picked=True, settled=True, account=None, back='', missing='',
                          values=dict(values, runtime=ACCESS))
        if text.strip():
            self.start()
        elif kept := self.left_words(self.place_of(values)):
            kept[0].close()
            # Not in the box by itself: words typed blind would go out behind them
            self.panel['left'] = True
            self.say('What you typed here before was not sent · up brings it back', 30)

    # its words, for when the window goes away. Those of a thread are in its own file

    @staticmethod
    def place_of(values):
        return [values['project'], values.get('folder') or '']

    def save_words(self, background=False):
        """Not from save(): what is sent has to be in the thread's file first"""
        p, now = self.panel, ''
        if p and p['kind'] == 'new':
            now = self.own_words()
            if self.starting and now == self.editor.text:
                now = ''
            now = '\n'.join(filter(None, (now, self.half_edited())))
        text = '\n'.join(t for t in (self.unsent, now) if t.strip())
        if not text:
            if self.words:
                self.words.discard()
                self.words = None
            return
        if not self.words:
            self.words = self.words_file(new_id())
        if now:
            self.words.about['place'] = self.place_of(p['values'])
        self.words.save(dict(self.words.about, text=text), background=background)

    def words_file(self, key, **about):
        kept = self.kept(key, 'words-')
        kept.about = dict(about, id=key, base=self.client.base)
        return kept

    def left_words(self, place=None):
        """The newest file of a window that is gone, locked, and what is in it"""
        def age(path):
            try:
                return -path.stat().st_mtime
            except OSError:
                return 0
        for path in sorted(self.cache_folder().glob('words-*.json'), key=age):
            try:
                about = json.loads(path.read_text())
                if about['base'] != self.client.base or place and about.get('place') != place:
                    continue
                kept = self.words_file(about['id'], place=about.get('place'))
            except (OSError, ValueError, KeyError, TypeError):
                continue
            text = self.read_since(kept.load()).get('text')
            if text and isinstance(text, str):
                return kept, text
            kept.close()

    def take_words(self, place=None):
        self.save_words()
        found = None if self.words else self.left_words(place)
        if not found:
            return ''
        self.words, text = found
        return text

    def offered(self):
        """T3 takes any model's name, so one that is gone has to be noticed here"""
        p = self.panel
        if not p or p['kind'] != 'new':
            return
        values = p['values']
        old = values['selection']
        if not self.catalog:
            self.say('T3 offers no models')
            return
        model = self.chosen(old)
        if not model:
            model = next((m for m in self.catalog if old and m['instance'] == old['instanceId']),
                         self.catalog[0])
            if old:
                self.say(f"{old['model']} is no longer on offer: {label(model)} instead", 12)
            old = self.client.selection(model['instance'], model['model'], **carried(old, model))
        values['selection'] = old

    def enter_field(self, field, words=''):
        p = self.panel
        p['field'], p['filter'] = field, Editor(words)
        rows = self.shown() if field else []
        p['at'] = next((i for i, r in enumerate(rows) if r['here'] and not words), 0)

    def typed(self):
        """Without the line break that open_panel() put after what came back"""
        p = self.panel
        return p['text'].text[:-1] if p['back'] and p['text'].text == p['back'] else \
            p['text'].text

    def close_panel(self):
        text = self.own_words()
        if self.panel['kind'] == 'new' and text.strip() and not (
                self.starting and text == self.editor.text):
            # While the panel still says for which folder
            self.save_words()
            self.unsent = '\n'.join(filter(None, (self.unsent, text)))
            self.say('Not started · /new brings back what you typed')
        self.panel = self.moving = None
        if not self.thread:
            self.picker = True

    def panel_key(self, kind, key):
        p = self.panel
        new, field = p['kind'] == 'new', p['field']
        if key != 'enter':
            self.moving = None
        if new and not field and (self.list_key(kind, key) or
                                  p['text'].take(kind, key, self.key)):
            return
        if kind == 'key' and key in ('esc', 'c-c'):
            if new and field:
                self.enter_field(None)
            else:
                self.close_panel()
        elif new and not field and kind == 'key' and not p['text'].text and (
                key == 'c-d' or key == 'up' and p.get('left')):
            if key == 'c-d':
                self.running = False
            else:
                p['left'] = self.notice = ''
                p['text'].set(self.take_words(self.place_of(p['values'])))
        elif new and key in ('tab', 's-tab'):
            ring = [None, *(f for f in FIELDS
                            if f not in ('account', 'effort') or self.choices(f))]
            self.enter_field(ring[(ring.index(field) + (1 if key == 'tab' else -1)) % len(ring)])
        elif kind == 'key' and key == 'enter':
            rows = self.shown() if field else []
            if new and not field:
                if not self.still_looking():
                    self.start()
            elif rows:
                value = rows[min(p['at'], len(rows) - 1)]['value']
                if new:
                    self.fill(field, value)
                    self.enter_field(None)
                elif self.apply(field, value):
                    self.close_panel()
        elif field and (kind == 'wheel' or key in ('up', 'down')):
            step = key if kind == 'wheel' else 1 if key == 'down' else -1
            p['at'] = max(0, min(p['at'] + step, len(self.shown()) - 1))
        elif field:
            if kind in ('text', 'paste'):
                p['filter'].insert(flat(key))
            elif kind == 'key':
                p['filter'].key(key)
            p['at'] = 0
        elif kind in ('text', 'paste'):
            p['text'].insert(key)
        elif key in ('m-enter', 's-enter', 'c-j', 'c-enter'):
            p['text'].insert('\n')
        elif key in ('up', 'down'):
            self.older(1 if key == 'down' else -1)
        elif kind == 'key':
            p['text'].key(key)

    def fill(self, field, value):
        values = self.panel['values']
        if field == 'project':
            values.update(project=value, folder='')
            self.panel.update(settled=False, missing='')
            self.native_account(value)
        elif field == 'account':
            self.panel['picked'] = True
            values['selection'] = self.on_account(values['selection'], self.catalog, value)
        else:
            if field == 'model':
                was = self.accounts.of((values['selection'] or {}).get('instanceId'))
                self.panel['account'] = was if was and was != CODEX else self.panel['account']
            values['selection'] = self.selected(field, value, values['selection'])

    def selected(self, field, value, old):
        """The whole selection with one thing changed"""
        if field == 'model':
            return self.client.selection(value['instance'], value['model'],
                                         **carried(old, value))
        model = self.chosen(old)
        return self.client.selection(old['instanceId'], old['model'], **{
            **carried(old, model), effort_option(model)['id']: value})

    def panel_rows(self, w, h):
        p = self.panel
        new, field = p['kind'] == 'new', p['field']
        name = 'New thread' if new else {'mode': 'Permission mode'}.get(field, field.title())
        hint = '↑ ↓ choose · enter select · esc back' if field else \
            'enter starts · tab changes · esc back'
        out = [f' {BOLD}{MAUVE}{name}{RESET}  {DIM}{fit(hint, w - 3 - width(name))}{RESET}']
        if new:
            v, model = p['values'], self.chosen(p['values']['selection'])
            option = model and effort_option(model)
            place = clean(self.shell.projects.get(v['project'], {}).get('title'))
            if v.get('folder'):  # one below it, or of no project: those are all in the home one
                place = f"{clean(Path(v['folder']).name)} ({place})"
            cells = dict(project=place,
                         account=self.accounts.of((v['selection'] or {}).get('instanceId'))
                         if self.settled() else 'account…' * (len(self.accounts.homes) > 1),
                         model=label(model) if model else
                         clean((v['selection'] or {}).get('model') or 'loading models…'),
                         effort=clean(effort(v['selection']) or (option or {}).get('default')))
            line = f' {DIM}·{RESET} '.join(
                (USER_BG if f == field else '') + TEXT + text + RESET
                for f, text in cells.items() if text)
            out += [' ' + row for row in wrap(line, w - 2)]
        if not field:
            return out
        rows, room = self.shown(), max(1, min(h // 3, 8))
        p['at'] = max(0, min(p['at'], len(rows) - 1))
        start = max(0, p['at'] - room + 1)
        if not rows:
            word = 'Loading…' if field in ('model', 'effort') and not self.catalog else \
                'This model has no effort setting' if field == 'effort' and \
                not self.choices(field) else 'No matches'
            out.append(f' {DIM}{word}{RESET}')
        column = max([width(r['text']) for r in rows], default=0)
        for i, r in enumerate(rows[start:start + room], start):
            text = fit(r['text'], w - 6)
            note = fit(r['note'], max(0, w - 8 - max(column, width(text))))
            out.append(f' {USER_BG + BLUE + "❯" if i == p["at"] else " "} '
                       f'{BLUE if r["here"] else FAINT}{"●" if r["here"] else " "} {TEXT}{text}'
                       f'{" " * (column - width(text))}  {DIM}{note}{RESET}')
        return out

    def panel_box(self, h, w):
        p = self.panel
        if not p['field']:
            return self.box(p['text'], h, w, MAUVE, 'First message, or enter for an empty thread')
        editor, lead = p['filter'], f" {p['field'].title()} "
        room = max(1, w - width(lead) - 1)
        start = 0
        while width(editor.text[start:editor.at]) >= room:
            start += 1
        ghost = '' if editor.text else 'type to filter'
        return ([f'{MAUVE}{lead}{RESET}{fit(editor.text[start:], room)}{FAINT}{ghost}{RESET}'],
                (0, width(lead + editor.text[start:editor.at])))

    # a new thread. Its box is open before T3 has made it

    def start(self):
        p = self.panel
        if self.no_thread_yet(self.typed()):
            return
        v, text = p['values'], self.typed()
        hidden = self.hidden(text)
        if hidden:
            self.save_words()  # while the panel still says for which folder
        self.panel = None
        self.unsent = '\n'.join(filter(None, (self.unsent, hidden)))
        self.begin(dict(base=self.client.base, cid=new_id('cc-t3-ui:'),
                        title=title_of(MARK.sub('', text)),
                        native=not p['picked'] and bool(p['missing'] or not p['settled']),
                        **v), text=text)
        if hidden:
            self.say('What else you typed is kept · /new brings it back', 12)

    def begin(self, launch, kept=None, text=''):
        if self.starting:
            # What was in its box went through the panel, and is the text
            kept = dict(stash=self.stash, cleared=self.cleared)
            self.drop_start()
        elif self.thread:
            self.places[self.thread.id] = (self.top, self.follow, self.unseen)
            self.previous = self.thread.id
        self.leave()
        self.mail_result, self.history = None, []
        t = Thread('new')
        t.loaded = True
        t.thread = self.launched(launch)
        self.put_up(t, self.kept('new:' + launch['cid'], 'new-'), kept or {})
        # Never given to T3: that only happens once the thread is there
        for m in reversed(self.lost):
            self.put_back(m['text'])
        self.lost = []
        if text.strip():
            self.sending.append(self.opening(text))
        self.starting = dict(launch=launch, state='starting')
        self.save()
        self.save_words()
        self.launch()

    @staticmethod
    def opening(text):
        return {'cid': new_id('cc-t3-ui:'), 'mid': new_id(), 'text': text,
                'mode': {'type': 'queue_after_active'}, 'state': 'sending', 'cold': False}

    @staticmethod
    def launched(launch):
        return dict(title=launch['title'], projectId=launch['project'],
                    modelSelection=launch['selection'], runtimeMode=launch['runtime'],
                    interactionMode=INTERACTION[0])

    def launch(self):
        s = self.starting
        s['state'], a = 'starting', s['launch']
        asked_for = a['title']

        def done(result):
            if self.starting is not s:
                return
            if isinstance(result, Uncertain):
                s['state'] = 'unsure'
                if self.client.link_up.is_set():
                    self.launch()
            elif isinstance(result, Exception):
                s.update(state='failed', error=str(result), anyway=isinstance(result, NoProvider))
                self.sure_at = time.monotonic() + SURE
                waiting, self.sending = self.sending, []
                for m in reversed(waiting):
                    self.put_back(m['text'])
                self.save()
            else:
                tid, a['selection'] = result
                self.started(tid)
                if a['title'] != asked_for:
                    self.say(f"Named {a['title']}, as another agent has the first name", 12)

        def run():
            # Here and not before the box opens: what is typed next must not wait for it
            selection = a['selection']
            models = self.offers(selection)
            if not models:
                raise T3Error('T3 offers no models')
            if not selection:
                selection = self.client.selection(models[0]['instance'], models[0]['model'])
            if a.get('native'):
                # Enter came before the panel knew the folder's account
                self.know_accounts()
                folder = self.folder(a['project'])
                account = folder and self.accounts.new(folder)
                selection = self.on_account(selection, models, account) if account else selection
                missing = not a.get('asked') and self.missing(selection, models, account)
                if missing:
                    a['selection'] = selection
                    raise NoProvider(missing)
            model = next((m for m in models if same(m, selection)), None)
            if not model:
                raise T3Error(f"{selection['model']} is no longer on offer")
            # One T3 was asked for may be there already, and asking again only finds it
            if model['driver'] == 'claudeAgent' and not a.get('asked'):
                account = self.accounts.of(selection['instanceId'])
                if self.accounts.paused(account, self.folder(a['project'])):
                    raise T3Error(f'new {account} sessions are paused here by account-limits')
            with contextlib.nullcontext() if self.demo or a.get('asked') else naming():
                if not a.get('asked'):
                    a['title'] = self.free_name(a['title'])
                a['asked'] = True
                return self.client.launch(a['project'], a['title'], selection, a['cid'],
                                          runtime=a['runtime'],
                                          **({'folder': a['folder']} if a.get('folder') else {})
                                          ), selection
        self.do(run, done)

    def named_by_t3(self):
        """T3 writes titles, and does not know that a name is an address"""
        for tid, was in list(self.seeded.items()):
            title = clean((self.shell.threads.get(tid) or {}).get('title') or '')
            if title in ('', was):
                continue
            del self.seeded[tid]
            sid = self.thread.sid() if self.thread and self.thread.id == tid else ''

            def run(tid=tid, title=title, sid=sid):
                with contextlib.nullcontext() if self.demo else naming():
                    free = self.free_name(title, tid, sid)
                    if free != title:
                        self.client.rename(tid, free)
            self.do(run, lambda result: None)

    def rename(self, words):
        t = self.thread

        def run():
            if not words:
                return self.client.rename(t.id)
            with contextlib.nullcontext() if self.demo else naming():
                if self.free_name(words, t.id, t.sid()) != words:
                    raise T3Error(f'another agent is called {words}')
                return self.client.rename(t.id, words)

        def done(result):
            if isinstance(result, Exception):
                self.say(f'not renamed: {result}', 12)
            elif not words:
                self.say('T3 is writing a new name', 5)
        if not words:
            self.seeded[t.id] = clean(t.thread.get('title') or '')
        self.do(run, done)

    def free_name(self, title, but='', sid=''):
        """wz and cc-peers reach an agent by its name, so no two have the same. `but` and
        `sid` are the thread it is for"""
        taken = {fold(clean(t['title'])) for t in self.shell.rows() if t['id'] != but}
        taken |= set() if self.demo else live_names(sid) if sid else live_names()
        free = title
        for n in itertools.count(2):
            if fold(free) not in taken:
                return free
            free = f'{title} {n}'

    def first(self, text):
        """Enter before the thread is there: held here, then sent like any other"""
        s = self.starting
        if s['state'] == 'failed' and s.get('anyway') and not self.sure():
            return
        if text.strip():
            self.lay_by()
            self.sending.append(dict(
                self.opening(text), now=bool(self.sending) and not is_command(text)))
            self.editor.set('')
        if s['state'] == 'failed':
            # T3 has answered the last id, and would only repeat it
            s['launch'] = dict(s['launch'], cid=new_id('cc-t3-ui:'), asked=False)
            if s.get('anyway'):
                s['launch']['native'] = False
            old, self.drafts = self.drafts, self.kept('new:' + s['launch']['cid'], 'new-')
            self.notice = ''
            self.save()
            old.discard()
            self.launch()
        else:
            self.save()

    def started(self, tid):
        s, waiting = self.starting, self.sending
        drafts = self.kept(tid)
        drafts.save(self.record())
        drafts.close()
        self.sending = []
        self.drop_start()
        self.open(tid)
        self.thread.thread = self.launched(s['launch'])
        self.lost, self.sending = [], waiting
        if waiting:
            waiting[0]['seed'] = s['launch']['title']
        for m in waiting:
            self.dispatch(m)

    def drop_start(self):
        self.drafts.discard()
        self.starting = self.thread = self.drafts = None

    def abandon(self):
        if self.starting['state'] == 'starting':
            self.say('Still starting it')
            return
        unsure = self.starting['state'] == 'unsure'
        # What up had too: its file goes
        text = '\n\n'.join(filter(None, (
            *(x for _, x in self.cleared), *(m['text'] for m in self.sending), self.stash,
            self.before, '' if self.from_history() else self.editor.text))).strip()
        self.sending = []
        self.drop_start()
        self.notice = ''
        if self.previous in self.shell.threads:
            self.open(self.previous)
        else:
            self.editor, self.picker = Editor(), True
        self.editor.killed = text or self.editor.killed
        # ctrl-y is over with the next thread or restart, and the file of this one is gone
        self.unsent = '\n'.join(filter(None, (self.unsent, text)))
        self.save_words()
        self.say(('It may still turn up in ctrl-p' if unsure else 'Not started') +
                 (' · ctrl-y or /new brings back what you typed' if text else ''))

    # the open thread

    def slash_setup(self, text):
        """True when the box is done with"""
        name, words = [*text[1:].split(None, 1), ''][:2]
        words = words.strip()
        if name == 'new':
            self.open_panel('new', words)
            return True
        if not self.ready():
            return False
        if name == 'rename':
            self.rename(words)
            return True
        if not words:
            self.open_panel(name)
            return True
        t = self.thread

        def go():
            if self.thread is not t or self.editor.text.strip() != text:
                return
            hits = matching(self.choices(name), words)
            if name == 'model':
                # Two accounts have the same models: this thread's own is what is meant
                mine = (t.thread.get('modelSelection') or {}).get('instanceId')
                hits = [r for r in hits if r['value']['instance'] == mine] or hits
            if len(hits) == 1:
                if self.apply(name, hits[0]['value']):
                    self.editor.set('')
                return
            self.editor.set('')
            self.open_panel(name, words=words if hits else '')
            self.say(f'"{words}" fits {len(hits)}, choose one' if hits else
                     'Plan mode is shift-tab' if (name, words) == ('mode', 'plan') else
                     f'nothing here is called "{words}"', 12)
        go() if name == 'mode' else self.with_models(go)
        return False

    def ready(self):
        t = self.thread
        if self.only_reads():
            return False
        if self.starting or not t.loaded or t.ended:
            self.say(t.ended or 'Once the thread is open')
        elif self.changing:
            self.say('Still waiting for the last change')
        else:
            return True

    def apply(self, field, value):
        """False when it has to be asked again, or cannot be"""
        t = self.thread
        if not self.ready():
            return False
        now = self.waiting('modelSelection') or t.thread.get('modelSelection')
        if field == 'mode':
            self.settle_on('runtimeMode', value)
            return True
        if same(value, now) if field == 'model' else value == effort(now):
            self.say('Already ' + self.running_on())
            return True
        if field == 'model' and t.runs and value['instance'] != now['instanceId']:
            if t.active() or t.queued():
                self.say(f"Moving to {value['provider']} has to wait until the turn is over")
                return False
            key = t.id, value['instance'], value['model'], self.editor.text
            if not self.moving or self.moving[0] != key:
                back = any(p.get('providerInstanceId') == value['instance']
                           for p in t.providerThreads.values())
                about = 'Back to its {} session, given what it missed' if back else \
                    'New {} session, given this thread as text'
                words = about.format(clean(value['provider'])) + ' · enter again'
                there, ran = t.had(value['instance'])
                sid = (there.get('nativeThreadRef') or {}).get('nativeId')
                cold = t3_safety.cold(sid, there.get('driver'), ran)
                if cold:  # its first message is not asked about again
                    used = (there.get('contextUsage') or {}).get('usedTokens') or 0
                    words = f"Enter again to go back · Reloading its {clean(value['provider'])} " \
                        'session uses extra quota' + f' ({used // 1000}k tokens)' * (used > 999)
                self.moving = key, words, (t.id, sid) if cold else None
                self.notice, self.sure_at = '', time.monotonic() + SURE
                return False
            if not self.sure():
                return False
            self.warned = self.moving[2]
        self.moving = None
        self.settle_on('modelSelection', self.selected(field, value, now))
        return True

    def toggle_plan(self):
        if self.ready():
            now = self.waiting('interactionMode') or self.thread.thread.get('interactionMode')
            self.settle_on('interactionMode', INTERACTION[now != 'plan'])

    # A change T3 will not take during a turn is kept until it does

    def waiting(self, name):
        return self.later.get(self.thread.id, {}).get(name)

    def settle_on(self, name, value):
        """What the thread already has only drops a change that was still waiting"""
        dropped = self.later.get(self.thread.id, {}).pop(name, None)
        if value == self.thread.thread.get(name):
            words = '' if value == ACCESS else self.value_words(name, value)
            self.say(('Stays ' if dropped else 'Already ') + words if words else
                     'Stays as it is' if dropped else 'Nothing to change')
        else:
            self.change(name, value)

    def value_words(self, name, value):
        if name == 'interactionMode':
            return 'in plan mode' if value == 'plan' else 'out of plan mode'
        return self.model_words(value) if name == 'modelSelection' else clean(value)

    def later_words(self):
        """For the thread that is open. T3 starts a queued message the moment a turn ends, and
        cannot be told to hold it, so that one may go first"""
        t = self.thread
        kept = self.later.get(t.id)
        if not kept:
            return ''
        when = 'after the queue' if t.queued() else 'after this turn' if t.active() else \
            'once its background work is over'
        return ', '.join(self.value_words(k, v) for k, v in kept.items()) + ' ' + when

    def busy(self, tid):
        if self.thread and self.thread.id == tid:
            return bool(self.thread.active())
        row = self.shell.threads.get(tid) or {}
        return (row.get('activityRunStatus') or row.get('status')) in ACTIVE

    def setter(self, name):
        return {'runtimeMode': self.client.set_runtime, 'modelSelection': self.client.set_model,
                'interactionMode': self.client.set_interaction}[name]

    def try_later(self):
        if self.changing or not self.later or time.monotonic() < self.later_at:
            return
        for tid, kept in list(self.later.items()):
            if not kept or tid not in self.shell.threads:
                del self.later[tid]
            elif not self.busy(tid):
                name = next(iter(kept))
                value = kept.pop(name)
                if self.thread and self.thread.id == tid and self.thread.loaded:
                    self.change(name, value)
                    return

                def done(result, tid=tid, name=name, value=value):
                    if self.keep(tid, name, value, result):
                        return
                    if isinstance(result, Exception):
                        self.say(f'not changed: {result}', 12)
                self.do(lambda tid=tid, name=name, value=value: self.setter(name)(tid, value),
                        done)

    def keep(self, tid, name, value, result):
        """T3's two refusals that only mean not yet. Its words are all it gives"""
        if isinstance(result, Uncertain) or not isinstance(result, T3Error) or not any(
                words in str(result) for words in ('has an active turn', 'still running background')):
            return False
        self.later.setdefault(tid, {}).setdefault(name, value)
        self.later_at = time.monotonic() + 1
        return True

    def facts(self):
        return [self.thread.thread.get(k) for k in
                ('modelSelection', 'runtimeMode', 'interactionMode')]

    def running_on(self):
        selection, runtime, interaction = self.facts()
        words = [self.model_words(selection), clean(runtime) if runtime != ACCESS else '']
        return ' · '.join(filter(None, words + ['plan'] * (interaction == 'plan')))

    def change(self, name, value):
        tid, setter = self.thread.id, self.setter(name)
        c = self.changing = dict(thread=self.thread, name=name, value=value, before=self.facts(),
                                 until=None)

        def done(result):
            newer = self.changing if self.changing is not c else None
            if newer and (newer['thread'].id, newer['name']) == (tid, name):
                return  # that one has this in it, and is what waits if T3 says not yet
            kept = self.keep(tid, name, value, result)
            if self.changing is not c:
                return
            if kept:
                self.changing = None
            elif isinstance(result, Exception):
                self.changing = None
                word = 'not confirmed' if isinstance(result, Uncertain) else 'not changed'
                self.say(f'{word}: {result}', 12)
            else:
                c['until'] = time.monotonic() + 3
        self.do(lambda: setter(tid, value), done)

    def changed(self):
        """T3's own thread is what gets shown, not what it was asked for"""
        c = self.changing
        if not c:
            self.try_later()
            return
        if c['thread'] is not self.thread:
            self.changing = None
        elif self.facts() != c['before']:
            self.changing = None
            self.say('Now ' + self.running_on() +
                     (' · from the next turn' if self.thread.active() else ''))
        elif c['until'] and time.monotonic() > c['until']:
            self.changing = None
            self.say('T3 said yes, but it is still ' + self.running_on(), 12)
