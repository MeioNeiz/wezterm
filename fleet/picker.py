"""Display-only Linux terminal hints for the background roster digest."""
import os
from pathlib import Path
import re

from codex_fleet import ID, RECORDS, STATE, process, read
from topics import topics

OPTIONS = set('''-c --config --enable --disable -i --image -m --model --local-provider
-p --profile -s --sandbox -a --ask-for-approval -C --cd --add-dir --remote
--remote-auth-token-env --color --output-schema -o --output-last-message'''.split())
OTHER = set('''agents login logout mcp plugin app-server remote-control completion
update doctor sandbox debug queue archive delete migrate-rollouts migrate-nfs-db
unarchive exec-server features help'''.split())


def mode(args):
    args = iter(args)
    for word in args:
        if word in OPTIONS:
            next(args, None)
        elif word == '--':
            break
        elif word in OTHER or word in ('--help', '-h', '-V', '--version'):
            return None
        elif word in ('exec', 'e', 'review'):
            return 'exec'
        elif not word.startswith('-'):
            break
    return 'interactive'


def launch_mode(args):
    # Only global flags before the command or prompt are diagnostic evidence.
    args = iter(args)
    for word in args:
        if word == '--' or not word.startswith('-'):
            break
        if word == '--no-daemon':
            return 'no-daemon'
        if word == '--remote' or word.startswith('--remote='):
            return 'remote'
        if word in OPTIONS:
            next(args, None)
    return 'default'


def fields(path):
    return path.read_bytes().decode(errors='replace').rstrip('\0').split('\0')


def clean(value):
    return re.sub(r'[\x00-\x1f\x7f-\x9f]', '', value).strip()[:100]


def foreground(proc):
    # Restrict to a real CLI in the controlling tty's foreground process group.
    # A Node wrapper, an app server and tools inheriting the pane are not agents.
    if proc.stat().st_uid != os.getuid() or read(proc/'comm') not in ('codex', 'codex.exe'):
        return
    pid = int(proc.name)
    p = process(pid)
    if not p or not p['foreground']:
        return
    args = fields(proc/'cmdline')
    if not re.fullmatch(r'codex(?:\.exe)?', Path(args[0]).name):
        return
    kind = mode(args[1:])
    if not kind:
        return
    env = dict(s.split('=', 1) for s in fields(proc/'environ')
               if s.startswith(('WEZTERM_PANE=', 'WEZTERM_REMOTE_PANE=', 'CC_CODEX_NAME=', 'HOME=')))
    # Keep each fleet within its own home, including disposable PTY fixtures.
    if env.get('HOME') != str(Path.home()):
        return
    pane = env.get('WEZTERM_PANE') or env.get('WEZTERM_REMOTE_PANE', '')
    if not re.fullmatch('[0-9]+', pane):
        return
    cwd = clean((proc/'cwd').readlink().name)
    if process(pid) == p:
        # No command text, prompt, guessed thread id or routable address.
        return pane, kind, clean(env.get('CC_CODEX_NAME', '')), cwd, pid, p['start'], launch_mode(args[1:])


def emit(registered=None):
    if registered:
        for sid, title in topics(sid for _, sid in registered).items():
            print('#topic', sid, title, sep='\t')
    seen = {}
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            item = foreground(proc)
            if item:
                pane = item[0]
                # One display slot even when several foreground processes share a tty.
                if pane not in seen or int(item[5]) < int(seen[pane][5]):
                    seen[pane] = item
        except (OSError, ValueError, IndexError):
            continue
    for item in seen.values():
        print('#picker', *item[:6], sep='\t')
        if item[1] == 'interactive':
            print('#codex-mode', item[0], item[6], sep='\t')
    # A stopped or killed managed CLI can leave a hook file in the shell.
    for path in STATE.glob('[0-9]*'):
        if path.name in seen or not path.name.isdigit():
            continue
        sid = read(path).split('\t')[-1]
        if ID.fullmatch(sid) and ((registered is not None and (path.name, sid) not in registered)
                                  or (registered is None and (RECORDS/(sid+'.json')).is_file())):
            print('#inactive', path.name, sid, sep='\t')
