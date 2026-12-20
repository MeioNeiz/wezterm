"""One Linux snapshot of check.sh jobs sharing the caller's Zig tokens."""
import contextlib
from dataclasses import dataclass
import os
from pathlib import Path
import select
import stat
import time

from codex_fleet import CC, MAP, TRANSFERS, check, read

PROC = Path('/proc')


@dataclass
class Job:
    pid: int
    ticks: int
    age: int
    kind: str
    phase: str
    pane: str
    thread: str
    claude: str


def started(process):
    # comm can contain spaces and parentheses. Field 22 is measured from boot.
    return int((process/'stat').read_text().rsplit(')', 1)[1].split()[19])


def children(process):
    ids = (process/'task'/process.name/'children').read_text().split()
    return [PROC/p for p in ids]


def script(process):
    args = (process/'cmdline').read_bytes().split(b'\0')
    if len(args) >= 3 and args[0].split(b'/')[-1] == b'bash':
        return args[1], args[2:-1]
    return b'', []


def phase(process, lock, heavy):
    # The wrapper, wow-gate and --gated Bash are one check. Never probe a lock
    # with flock. Inherited locks can have PID 0 in fdinfo on WSL.
    kids = children(process)
    for child in kids:
        if script(child)[0].split(b'/')[-1] == b'wow-gate':
            for inner in children(child):
                if script(inner)[1][:1] == [b'--gated']:
                    return phase(inner, lock, heavy)
            return 'wait gate'
    held = 0
    admission = False
    for fd in (process/'fd').iterdir():
        with contextlib.suppress(OSError):
            target = os.readlink(fd)
            if target == lock+'.turn':
                admission = True
            if target in (lock, lock+'.2'):
                info = (process/'fdinfo'/fd.name).read_text()
                held += 'FLOCK  ADVISORY  WRITE' in info
    names = {read(c/'comm') for c in kids}
    if held == (2 if heavy else 1):
        if heavy and 'sleep' in names:
            return 'wait memory'
        return 'building' if 'tee' in names else 'tokens held'
    if 'sleep' in names or held:
        return 'wait token'
    if 'flock' in names and admission:
        return 'wait admission'
    return 'preparing/unknown'


def meiosim(process):
    # Other projects have tools/check.sh too. Bash keeps its script on fd 255.
    script_fd = process/'fd/255'
    if not stat.S_ISREG(script_fd.stat().st_mode):
        return False
    with script_fd.open('rb') as f:
        header = f.read(4096)
    return b'MEIOSIM_LOCK' in header and b'WOW_GATE' in header


def snapshot():
    check((PROC/'self/task').is_dir(), 'Linux host /proc required')
    uptime = float((PROC/'uptime').read_text().split()[0])
    hz = os.sysconf('SC_CLK_TCK')
    default = str(Path.home()/'.cache/meiosim-zig.lock')
    lock = os.getenv('MEIOSIM_LOCK') or default
    jobs = []
    for p in PROC.iterdir():
        if not p.name.isdecimal():
            continue
        try:
            if p.stat().st_uid != os.getuid() or read(p/'comm') != 'bash':
                continue
            path, args = script(p)
            if not (b'/'+path).endswith(b'/tools/check.sh'):
                continue
            if args[:1] == [b'status']:
                continue
            # Exclude inner gated processes. The outer PID
            # measures queue plus build time, even in a scratch checkout.
            if args[:1] == [b'--gated']:
                continue
            ticks = started(p)
            env = dict(v.split('=', 1) for v in
                       os.fsdecode((p/'environ').read_bytes()).split('\0') if '=' in v)
            base = (env.get('HOME') or '')+'/.cache/meiosim-zig.lock'
            if (env.get('MEIOSIM_LOCK') or base) != lock:
                continue
            if env.get('MEIOSIM_ZIG_HELD') or not meiosim(p):
                continue
            opts = args[:args.index(b'--')] if b'--' in args else args
            kind = ('build' if args[:1] == [b'build'] else
                    'ci' if b'--ci' in opts else 'test')
            try:
                state = phase(p, lock, kind != 'test')
            except OSError:
                state = 'changing/unknown'
            if ticks == started(p):
                jobs.append(Job(int(p.name), ticks, max(0, int(uptime - ticks/hz)),
                                kind, state, env.get('WEZTERM_PANE', ''),
                                env.get('CODEX_THREAD_ID', ''), env.get('CLAUDE_PID', '')))
        except (OSError, IndexError, ValueError):
            continue  # Exited or inaccessible during this sample.
    return sorted(jobs, key=lambda job: job.ticks)


def attribution(job, rows, tasks):
    if not job.pane.isdecimal() or not (job.thread or job.claude):
        return 'unresolved'
    matches = [r for r in rows if r[4] == job.pane]
    if len(matches) != 1:
        return 'unresolved'
    sid, name, state, _, pane, _, pid, _, since = matches[0]
    if (read(MAP/pane) != sid or not since.isdecimal()
            or int(since) > (time.time() - job.age + 1)*1000
            or (job.thread and job.thread != sid)
            or (job.claude and job.claude != pid)):
        return 'unresolved'
    labels = [f'{k}[{t["state"]}]' for k, t in tasks.items()
              if t.get('sid') == sid and t['state'] != 'verified']
    flags = ''
    if (CC/'fleet/hold'/sid).exists():
        flags += ' held'
    if (TRANSFERS/sid).exists():
        flags += ' frozen'
    binding = labels[0] if len(labels) == 1 else 'reconcile assignment'
    return f'{name} p{pane} {state}{flags} {binding}'


def wait(jobs, seconds):
    """One kernel wait for any observed wrapper exit. No agent or gate polling."""
    check(hasattr(os, 'pidfd_open'), 'pidfd support required to wait')
    poll = select.poll()
    with contextlib.ExitStack() as stack:
        watched = {}
        for job in jobs:
            try:
                fd = os.pidfd_open(job.pid)
                stack.callback(os.close, fd)
                if started(PROC/str(job.pid)) != job.ticks:
                    return 'Check PID changed. Reconcile.'
            except (ProcessLookupError, FileNotFoundError):
                return f'Check {job.pid} disappeared. Reconcile.'
            watched[fd] = job.pid
            poll.register(fd, select.POLLIN)
        events = poll.poll(seconds*1000)
        if not events:
            return 'Timeout. No observed exit.'
        return f'Check {watched[events[0][0]]} exited. Inspect evidence. Result unknown.'


def report(ledger, rows, seconds):
    check(0 <= seconds <= 86400, 'wait must be 0..86400 seconds')
    jobs = snapshot()
    waiting = sum(j.phase.startswith('wait ') for j in jobs)
    building = sum(j.phase == 'building' for j in jobs)
    print(f'Visible checks {len(jobs)}, waiting {waiting}, building {building}. '
          'Elapsed includes queue time. Keep assignments reserved.')
    for j in jobs:
        who = attribution(j, rows, ledger.get('tasks', {}))
        print(f'{j.age//60}m{j.age%60:02}s pid {j.pid} {j.kind} {j.phase} | {who}')
    ready = [k for k, v in ledger.get('steps', {}).items() if v['state'] == 'ready']
    if ready:
        print('Review independent leader work | ' + ', '.join(ready))
    print('Check exits and missing jobs prove neither success nor vacancy.', flush=True)
    if seconds and jobs:
        print(wait(jobs, seconds))
