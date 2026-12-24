"""cc-spawn's hands in T3: `launch`, `check` and `watch`. docs/notes/t3-ui.md

`launch` starts a thread with nothing in it and says so on stdout, cc-spawn opens a pane on
it, and only then gives the prompt on stdin, one line of JSON. So whatever fails before that
has started no agent, and cc-spawn may start a native one. A stdin that ends without a whole
line, as when cc-spawn is killed, takes the thread back. One connection for all of it: T3's
login and logout are a second each."""
import argparse
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time
import types
import uuid
from pathlib import Path

import t3_safety
from t3_client import Client, T3Error, Uncertain, Unsent, message, new_id, wait_until
from t3_setup import ACCESS, EFFORTS, effort_option
from t3_talk import PLAIN
from t3_view import ACTIVE, Shell, Thread, clean, fold

# How each answer to cc-spawn begins. NO: nothing runs, a native agent is safe. MAYBE: it is not
YES, NO, HELD, MAYBE = 0, 3, 4, 5
PATIENCE = 20
KEPT = 7 * 86400
TRIES, AGAIN = 5, 60
LONGEST = 20000
WAKES_IN = 3  # s for T3 to start the turn that what ended in the background wakes
HELD_FOR = 5  # s a job waits behind a stopped turn before it counts as held
US = '\x1f'


class No(Exception):
    def __init__(self, text, code=NO):
        super().__init__(text)
        self.code = code


class T3:
    """A connection and T3's list of projects and threads"""

    def __init__(self, label='cc-spawn'):
        self.label = label

    def __enter__(self):
        self.shell, self.news = Shell(), threading.Event()
        self.client = Client(on_event=self.event, label=self.label).start()
        self.client.subscribe('shell', 'orchestration.subscribeShell', {})
        if not wait_until(lambda: self.shell.loaded, 15):
            self.client.close()
            raise Unsent('T3 did not answer')
        return self

    def __exit__(self, *_):
        self.client.close()

    def event(self, name, value):
        if name == 'shell':
            self.shell.apply(value)
        elif name == 'whole':
            self.full.apply(value)
        self.news.set()

    def thread(self, tid):
        t = Thread(tid)
        t.apply(self.client.projection(tid))
        return self.whole(tid) if t.lacks() else t

    def whole(self, tid):
        """With all it said: a projection leaves old items out"""
        self.full = Thread(tid)
        self.client.subscribe('whole', 'orchestration.subscribeThread', {'threadId': tid})
        if not wait_until(lambda: self.full.loaded, 15):
            raise Unsent('T3 did not answer')
        return self.full


def settle(ask, patience=PATIENCE):
    """`ask` with one command id, repeated until T3 has answered. Uncertain is raised only
    when T3 may have taken it, any other T3Error only when it has not"""
    asked, end = None, time.monotonic() + patience
    while True:
        try:
            return ask()
        except Uncertain as error:
            asked = error
        except Unsent as error:
            if time.monotonic() >= end:
                raise asked or error from None
        except T3Error as error:
            if asked:
                raise Uncertain(str(error)) from None
            raise
        if time.monotonic() >= end:
            raise asked
        time.sleep(0.3)


@contextlib.contextmanager
def alone(tid):
    """Two that add to one waiting message at once would lose the first's words"""
    path = pending()/'adding'
    path.mkdir(parents=True, exist_ok=True)
    with (path/re.sub(r'\W', '-', tid)).open('w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def add(t3, tid, mid, text):
    """The id of the message it went in: one of an agent's that waits last takes it, so that
    several reports are one turn. None when it needs a turn itself. Under alone()"""
    t = t3.thread(tid)
    last = (t.queued() or [{}])[-1]
    if last.get('queueHeld'):
        return None  # in there it would wait too, a turn of its own lets all go
    m = t.messages.get(last.get('userMessageId')) or {}
    said = m.get('text') or ''
    whole = f'{said}\n\n{text}'
    # A command is one only at the start of a turn, and takes all of it
    if not str(m.get('id')).startswith(PLAIN) or '/' in (said[:1], text[:1]) or len(whole) > LONGEST:
        return None
    try:
        settle(lambda: t3.client.command('queued-run.edit', f'add:{mid}', threadId=tid,
                                         runId=last['id'], text=whole))
    except Uncertain:
        raise
    except T3Error:
        return None  # its turn has begun
    return m['id']


# where and on what

def git(folder, *args):
    done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    return done.stdout.strip() if done.returncode == 0 else ''


def checkout(cwd):
    """The main checkout of the repository `cwd` is in"""
    common = git(cwd, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    return Path(common).parent if common.endswith('/.git') else None


def repository(cwd):
    """The checkout a project would be made of: of a submodule the one it is part of. None for
    one around the home folder too, or all there would be its project"""
    main = checkout(cwd)
    if not main and (above := git(cwd, 'rev-parse', '--show-superproject-working-tree')):
        return repository(Path(above))
    return None if main in Path.home().resolve().parents else main


def nearest(shell, cwd):
    """The project around this folder in its own checkout, then around the repository that is a
    worktree of: worktrees lie anywhere, also in another project. The one on the home folder
    also takes what is in no repository and no project"""
    roots = {Path(p['workspaceRoot']).resolve(): p for p in shell.projects.values()
             if p.get('workspaceRoot') and not p.get('archivedAt')}
    main, home = repository(cwd), Path.home().resolve()
    around = [cwd, *cwd.parents]
    if main:
        top = Path(git(cwd, 'rev-parse', '--show-toplevel') or cwd)
        around = [f for f in around if f == top or top in f.parents] + [main, *main.parents]
    else:
        around.append(home)
    folder = next((f for f in around if f in roots), None)
    return folder and (roots[folder], folder)


def project(shell, cwd):
    if found := nearest(shell, cwd):
        return found
    raise No(f'no T3 project for {cwd} (t3 project add {checkout(cwd) or cwd})')


def missing(shell, cwd):
    """The folder to add so that `cwd` can run in T3, None when nothing is. A repository is a
    project of its own, all else is in the one on the home folder: a project takes in every
    repository two folders down, eight of them for a Windows profile, over /mnt/c"""
    home, main, found = Path.home().resolve(), repository(cwd), nearest(shell, cwd)
    if found and (found[1] != home or main in (None, home)):
        return None
    return main or home


def planned(shell, cwd):
    """project(), without an id while added() still has to make it"""
    want = missing(shell, cwd)
    return ({'id': ''}, want) if want else project(shell, cwd)


def added(client, read, cwd):
    """The projects read() gives, with one for `cwd`"""
    shell = read()
    want = missing(shell, cwd)
    if not want:
        return shell
    try:
        if want == Path.home().resolve() and not (want/'t3.json').exists():
            # T3 takes every repository two folders down into a project, and on macOS its look
            # into Documents and the like asks for permission. '.' is none of them
            (want/'t3.json').write_text('{\n  "ignoreRepositories": ["."]\n}\n')
        done = subprocess.run([client.t3, 'project', 'add', '--base-dir', client.base, str(want)],
                              capture_output=True, text=True, timeout=30,
                              stdin=subprocess.DEVNULL)
        why = (done.stderr or done.stdout).strip().splitlines()[-1:] if done.returncode else ''
    except (OSError, subprocess.TimeoutExpired) as error:
        why = [str(error)]

    def there():
        nonlocal shell
        shell = read()
        return missing(shell, cwd) is None
    # Refused also when another start was first with it
    if not wait_until(there, 1 if why else 10, 0.2) and not nearest(shell, cwd):
        raise No(f'T3 did not add {want}: {(why or ["no answer"])[0]}')
    return shell


def instance(config, driver, home):
    """The provider that logs in where the account does. As in cc-t3: an empty homePath is
    ~/.claude, and one set to ~/.claude is another keychain entry, so nobody's account"""
    default = 'claudeAgent' if driver == 'claudeAgent' else driver
    settings = (config.get('settings') or {}).get('providerInstances') or {}
    settings = {default: {'driver': default}, **settings}
    want = Path(home).expanduser() if home else None
    if driver == 'claudeAgent' and want == Path.home()/'.claude':
        want = None
    fits = []
    for name, s in settings.items():
        if s.get('driver') != driver:
            continue
        path = (s.get('config') or {}).get('homePath')
        if (Path(path).expanduser() if path else None) == want:
            fits.append(name)
    who = 'Codex' if driver == 'codex' else 'Claude'
    if not fits:
        raise No(f'no T3 {who} provider logs in from {home or "the default folder"}')
    fits.sort(key=lambda name: name != default)
    known = {p['instanceId']: p for p in config['providers']}
    for name in fits:
        p = known.get(name) or {}
        if p.get('enabled') and p.get('installed') is not False and p.get('status') != 'error':
            if (p.get('auth') or {}).get('status') == 'unauthenticated':
                continue
            return name
    raise No(f"T3's {who} provider for {home or 'the default folder'} is off, not signed in or "
             'not working')


def defaults(driver, home, cwd):
    """(model, effort) a terminal session would get"""
    if driver == 'codex':
        try:
            top = re.split(r'(?m)^\s*\[', (Path.home()/'.codex/config.toml').read_text())[0]
        except OSError:
            top = ''
        found = dict(re.findall(r'(?m)^\s*(\w+)\s*=\s*"([^"]*)"', top))
        return found.get('model'), found.get('model_reasoning_effort')
    found = {}
    for path in (Path(home or Path.home()/'.claude').expanduser()/'settings.json',
                 cwd/'.claude/settings.json', cwd/'.claude/settings.local.json'):
        try:
            found.update(json.loads(path.read_text()))
        except (OSError, ValueError, TypeError):
            pass
    model = found.get('model')
    return None if model == 'default' else model, found.get('effortLevel')


def selection(offers, driver, asked, effort, usual):
    """The nearest thing T3 offers to what was asked for, or a No. Newest models come first
    in its list, so an alias is the first of its family"""
    want = asked or usual[0] or ('opus' if driver == 'claudeAgent' else None)
    if not offers:
        raise No('T3 offers no models on that provider')
    base = (want or '').replace('[1m]', '')
    model = next((m for m in offers if not base or m['model'] == base), None) or next(
        (m for m in offers if re.match(rf'claude-{re.escape(base)}-\d', m['model'])), None)
    if not model:
        raise No(f'T3 does not offer the model {want}')
    options, levels = {}, effort_option(model)
    level = effort or usual[1]
    if level and levels and level in levels['values']:
        options[levels['id']] = level
    elif effort:
        raise No(f"T3 does not offer effort {effort} for {model['name']}")
    if want and want.endswith('[1m]') and any(
            o['id'] == 'contextWindow' and '1m' in o['values'] for o in model['options']):
        options['contextWindow'] = '1m'
    return Client.selection(model['instance'], model['model'], **options)


def worktree(cwd, name, dry, base=''):
    """(folder, branch when it was made here), named and placed as Claude Code does. With a
    `base` it is a new one, from there"""
    main = checkout(cwd)
    if not main:
        raise No(f'{cwd} is not in a repository T3 can make a worktree of')
    if (main/'.worktreeinclude').exists():
        raise No('.worktreeinclude is applied by Claude Code only')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', name):
        raise No(f'"{name}" does not name a worktree')
    path, branch = main/'.claude/worktrees'/name, 'worktree-' + name
    if path.exists():
        if git(path, 'rev-parse', '--show-toplevel') != str(path.resolve()):
            raise No(f'{path} is there and is no worktree')
        if base:
            raise No(f'{path} is there already')
        return path, ''
    if dry:
        return path, branch
    if not base:
        base = 'origin/HEAD' if git(main, 'rev-parse', '-q', '--verify', 'origin/HEAD') else 'HEAD'
    done = subprocess.run(['git', '-C', main, 'worktree', 'add', '-q', '--no-track', '-b',
                           branch, path, base], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    if done.returncode:
        raise No('no worktree: ' + (done.stderr.strip().splitlines() or ['git failed'])[-1])
    return path, branch


def discard(path, branch):
    """A worktree made here in which nothing ran. git keeps it if it is not clean"""
    main = checkout(path)
    if main and subprocess.run(['git', '-C', main, 'worktree', 'remove', path],
                               capture_output=True).returncode == 0:
        subprocess.run(['git', '-C', main, 'branch', '-D', branch], capture_output=True)


def make(t3, a, dry=False):
    """The thread, not made yet when `dry`"""
    driver = 'codex' if a.provider == 'codex' else 'claudeAgent'
    cwd = Path(a.cwd).resolve()
    usual = defaults(driver, a.home, cwd)
    place, root = planned(t3.shell, cwd)
    if a.name:
        # Of a launch T3 went away in: about to be removed, so its name is free
        left = [note.get('drop') for _, note in notes()]
        for t in t3.shell.rows():
            if fold(clean(t['title'])) == fold(a.name) and t['id'] not in left:
                raise No(f"--name {a.name} is held by a T3 thread (t3:{t['id'][-6:]}): pick "
                         'another topic, or archive that one', HELD)
    # A T3 that has just started is still finding its providers
    got = {}

    def ask():
        try:
            got['on'] = instance(t3.client.call('server.getConfig', {}), driver, a.home)
            return True
        except No as error:
            got['why'] = error
    if not wait_until(ask, 3, 0.3):
        raise got['why']
    offers = [m for m in t3.client.models() if m['instance'] == got['on']]
    chosen = selection(offers, driver, a.model, a.effort, usual)
    tid, branch, folder = new_id('thread:'), '', cwd
    title = a.name or f'{a.provider}-{tid[-6:]}'
    if a.worktree is not None:
        folder, branch = worktree(cwd, a.worktree or fold(title), True, a.base)
    if not dry:
        # Last, so that a start that ends in none or a native one leaves no project
        if not place['id']:
            place, root = project(added(t3.client, lambda: t3.shell, cwd), cwd)
        if a.worktree is not None:
            folder, branch = worktree(cwd, a.worktree or fold(title), False, a.base)
    level = next((o['value'] for o in chosen['options'] if o['id'] in EFFORTS), '')
    made = types.SimpleNamespace(id=tid, folder=str(folder), branch=branch, title=title,
                                 model=chosen['model'], effort=level)
    if dry:
        return made
    where = {'type': 'root'} if folder == root else {
        'type': 'existing_worktree', 'worktreePath': str(folder)}
    cid = new_id('cc-spawn:')
    try:
        settle(lambda: t3.client.call('orchestration.launchThread', {
            'commandId': cid, 'threadId': tid, 'projectId': place['id'], 'title': title,
            'creationSource': 'web', 'modelSelection': chosen, 'runtimeMode': a.access,
            'interactionMode': 'default', 'workspaceStrategy': where}))
    except T3Error as error:
        drop(t3, made)
        raise No(f'T3 did not make the thread: {error}') from None
    return made


def drop(t3, made):
    """Take back a thread nothing was said in. False when something was"""
    try:
        t = t3.thread(made.id)
        if t.runs or t.messages:
            return False
        t3.client.command('thread.delete', threadId=made.id)
    except (Unsent, Uncertain):
        # T3 is away and will bring the empty thread back with it. Only the thread: the
        # native agent started instead may be in that worktree by then
        write(pending()/f'drop-{uuid.uuid4()}.json', {'drop': made.id, 'at': time.time()})
        start_watch()
    except T3Error:
        pass  # not there
    if made.branch:
        discard(Path(made.folder), made.branch)
    return True


# the prompt, and the word to whoever started it

def pending():
    return Path.home()/'.claude/fleet/t3-finish'


def parent():
    """The agent whose shell cc-spawn ran in, T3 first: its agent is a native session too"""
    for kind, name in (('t3', 'T3CODE_THREAD_ID'), ('native', 'CODEX_THREAD_ID'),
                       ('native', 'CLAUDE_CODE_SESSION_ID')):
        if os.getenv(name):
            return {'kind': kind, 'id': os.environ[name]}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix('.part')
    part.write_text(json.dumps(value))
    part.replace(path)


def started_by(thread):
    """Who started a thread, kept for the turns it is given later"""
    return pending()/'started'/re.sub(r'\W', '-', thread[-36:])


def promise(thread, mid, name, new=False):
    """Whoever started a thread hears of each turn it gives it. Nobody else does: two agents
    that both answered each other's answers would never stop"""
    asker, path = parent(), started_by(thread)
    if not asker:
        return None
    if new:
        write(path, dict(asker, thread=thread))
    else:
        try:
            was = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        if was != dict(asker, thread=thread):
            return None
    note = pending()/f'{mid}.json'
    write(note, {'thread': thread, 'message': mid, 'name': name, 'parent': asker,
                 'at': time.time()})
    return note


# Waits for its parent to go, then leaves a child that never had one
STEP_OUT = '''import os, sys, time
end = time.monotonic() + 60
while os.getppid() == int(sys.argv[1]) and time.monotonic() < end:
    time.sleep(0.02)
if not os.fork():
    os.setsid()
    os.execv(sys.argv[2], sys.argv[2:])
'''


def outlive(*args, log=subprocess.DEVNULL):
    """Runs a script of ours past the agent that starts it. When a Claude session of T3's ends,
    T3 kills what it started: all that has its mark in the environment, and all that its look
    at the process table, once a second, found below it. No identity goes along either"""
    env = {k: v for k, v in os.environ.items() if k not in (
        'WEZTERM_PANE', 'WEZTERM_REMOTE_PANE', 'CODEX_THREAD_ID', 'T3CODE_THREAD_ID',
        'CLAUDE_CODE_SESSION_ID', 'T3CODE_CLAUDE_CLI')}
    subprocess.Popen([sys.executable, '-c', STEP_OUT, str(os.getpid()), sys.executable, '-B',
                      *args], env=env, cwd='/', stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                     start_new_session=True)


def start_watch():
    outlive(__file__, 'watch')


def send(t3, made, text):
    mid = new_id()
    if t3.thread(made.id).messages:
        raise No('something was already written in the thread', MAYBE)
    # Before the prompt, so a kill in between leaves a note that finds no turn
    note = promise(made.id, mid, made.title, new=True)
    try:
        settle(lambda: message(t3.client, made.id, mid, text, 'cc-spawn:' + mid, by='user'))
    except Uncertain as error:
        raise No(str(error), MAYBE) from None
    except T3Error:
        if note:
            note.unlink(missing_ok=True)
        raise
    finally:
        if note and note.exists():
            start_watch()


def say(code, *words):
    try:
        print(US.join((str(code), *(' '.join(str(w).split()) for w in words))), flush=True)
    except BrokenPipeError:
        pass  # cc-spawn is gone, which its stdin says too


def launch(a):
    # What kills cc-spawn's group must not stop this from taking the thread back
    os.setsid()
    pending().mkdir(parents=True, exist_ok=True)
    # From reading T3's names to having the thread: two at once would both take a free name
    with (pending()/'names').open('w') as names:
        fcntl.flock(names, fcntl.LOCK_EX)
        t3 = T3().__enter__()
        try:
            made = make(t3, a)
        except BaseException:
            t3.client.close()
            raise
    with contextlib.closing(t3.client):
        say(YES, made.id, made.folder, made.title, made.model, made.effort)
        line = sys.stdin.readline()
        if not line.endswith('\n'):
            drop(t3, made)
            return
        text = json.loads(line)
        if not text:
            return
        try:
            send(t3, made, text)
        except T3Error as error:
            if not drop(t3, made):
                raise No('something was already written in the thread', MAYBE) from None
            raise No(f'it did not take the prompt: {error}') from None
        sid = ''
        if a.sid:
            # It has one from its first turn on. None in time is no reason to start another
            with contextlib.suppress(T3Error):
                wait_until(lambda: t3.thread(made.id).sid(), PATIENCE, 0.3)
                sid = t3.thread(made.id).sid()
        say(YES, sid or '-')


def outcome(t, mid):
    """What to say of the turn that message began, None while it is not over. Its result may
    only come in a turn that its subagents or commands woke"""
    run = next((r for r in t.runs.values() if r.get('userMessageId') == mid), None)
    if not run or t.in_background():
        return None
    woken = [r for r in t.runs.values() if r['ordinal'] > run['ordinal'] and
             r['status'] != 'rolled_back' and
             (t.messages.get(r.get('userMessageId')) or {}).get('creationSource') == 'provider']
    turns = [run] + sorted(woken, key=lambda r: r['ordinal'])
    if any(r['status'] in ACTIVE + ('queued',) for r in turns):
        return None
    run, ids = turns[-1], {r['id'] for r in turns}
    said = [i.get('text') or '' for i in sorted(t.turnItems.values(), key=lambda i: i['ordinal'])
            if i.get('runId') in ids and i['type'] == 'assistant_message']
    last = ' '.join(clean(said[-1]).split()) if said else ''
    if run['status'] == 'completed':
        word = 'finished with a question' if last.endswith('?') else 'finished'
    else:
        word = {'failed': 'stopped on an error'}.get(run['status'], run['status'])
    return word + (': ' + (last if len(last) <= 400 else last[:399] + '…') if last else '')


def tell(t3, note, text):
    """True once the starter has it. Refused as any agent's message would be"""
    text = f"[from {note['name']}] {text}"
    to = note['parent']
    if to['kind'] == 'native':
        try:
            return subprocess.run([Path.home()/'.claude/bin/wz', 'send', '--later', to['id'], text],
                                  stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=60).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    try:
        t = t3.thread(to['id'])
        t3_safety.guard(t)()
        with alone(t.id):
            if not add(t3, t.id, 'done-' + note['message'], text):
                message(t3.client, t.id, 'done-' + note['message'], text,
                        'cc-spawn-done:' + note['message'])
        return True
    except (T3Error, t3_safety.Refused):
        return False


def toast(note, text):
    """Giving up is Jacob's to know: whoever is waiting will not hear"""
    try:
        subprocess.run([Path.home()/'.claude/bin/wz', 'notify', '--quiet', '--',
                        f"{note['name']}: its starter was not told", text],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        pass


def watch():
    """One for all launches, gone once every starter has been told"""
    pending().mkdir(parents=True, exist_ok=True)
    with (pending()/'lock').open('w') as lock:
        # A watcher on its way out may have missed the newest note: wait for it to go
        for _ in range(20):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(0.1)
        else:
            return
        seen, failed = {}, {}
        while notes():
            try:
                with T3() as t3:
                    while left := notes():
                        t3.news.clear()
                        for path, note in left:
                            step(t3, path, note, seen, failed)
                        t3.news.wait(2)
            except (T3Error, OSError):
                time.sleep(10)


def notes():
    out = []
    for path in pending().glob('*.json'):
        try:
            note = json.loads(path.read_text())
            if time.time() - note['at'] < KEPT:
                out.append((path, note))
                continue
            if 'drop' not in note:
                toast(note, 'not finished in a week')
        except (OSError, ValueError, KeyError, TypeError):
            pass
        path.unlink(missing_ok=True)
    return out


def waits(t, mid):
    """Queued behind a turn that was stopped or a restart of T3, which it does not go on from by
    itself"""
    run = next((r for r in t.runs.values() if r.get('userMessageId') == mid), {})
    ran = [r for r in t.runs.values() if r['status'] != 'queued']
    last = max(ran, key=lambda r: r['ordinal'], default={})
    return run.get('status') == 'queued' and not t.active() and (
        bool(run.get('queueHeld')) or last.get('status') in ('interrupted', 'cancelled'))


def step(t3, path, note, seen, failed):
    if 'drop' in note:
        # Written in since: somebody's thread now
        try:
            t = t3.thread(note['drop'])
            if not t.runs and not t.messages:
                t3.client.command('thread.delete', threadId=note['drop'])
        except (Unsent, Uncertain):
            raise
        except T3Error:
            pass  # not there
        path.unlink(missing_ok=True)
        return
    key, tid = note['message'], note['thread']
    tries, due = failed.get(key, (0, 0))
    if time.monotonic() < due:
        return
    row = json.dumps(t3.shell.threads.get(tid), sort_keys=True)
    if not tries and seen.get(key) == row:
        return
    try:
        t = t3.thread(tid)
        text = outcome(t, key)
        if not text and waits(t, key) and not note.get('held'):
            # Seen twice, as T3 may be about to start it
            since = seen.setdefault((key, 'waits'), time.monotonic())
            if time.monotonic() - since > HELD_FOR and tell(
                    t3, dict(note, message=key + '-held'),
                    'was stopped, and your job is held in its queue until it goes on'):
                write(path, dict(note, held=True))
            return
        seen.pop((key, 'waits'), None)
        if not text and t.in_background():
            seen[key, 'woken'] = None
        elif text and (key, 'woken') in seen:
            since = seen[key, 'woken'] = seen[key, 'woken'] or time.monotonic()
            if time.monotonic() - since < WAKES_IN:
                return
    except Uncertain:
        return
    except Unsent:
        raise
    except T3Error as error:
        path.unlink(missing_ok=True)
        toast(note, f'T3 no longer has it: {error}')
        return
    seen[key] = row
    if not text:
        return
    told = tell(t3, note, text)
    if told or tries + 1 >= TRIES:
        path.unlink(missing_ok=True)
        if not told:
            toast(note, text)
    else:
        failed[key] = (tries + 1, time.monotonic() + AGAIN)


def main():
    p = argparse.ArgumentParser(prog='t3_spawn')
    p.add_argument('does', choices=('check', 'launch', 'watch'))
    p.add_argument('--provider', choices=('claude', 'codex'), default='claude')
    for option in ('home', 'cwd', 'name', 'model', 'effort', 'base'):
        p.add_argument('--' + option, default='')
    p.add_argument('--worktree')
    p.add_argument('--access', default=ACCESS)
    p.add_argument('--sid', action='store_true')
    a = p.parse_args()
    if a.does == 'watch':
        return watch()
    try:
        if a.does == 'launch':
            return launch(a)
        with T3() as t3:
            made = make(t3, a, dry=True)
        say(YES, made.id, made.folder, made.title, made.model, made.effort)
    except No as error:
        say(error.code, error)
    except Exception as error:
        say(NO, error or type(error).__name__)


if __name__ == '__main__':
    main()
