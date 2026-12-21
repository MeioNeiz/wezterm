"""Optional Linux integration fixture. Supply paths to check.sh and wow-gate."""
import os
from pathlib import Path
import signal
import subprocess as sp
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[1]


def until(condition):
    deadline = time.monotonic() + 6
    while not condition():
        assert time.monotonic() < deadline, 'fixture timeout'
        time.sleep(.01)


def exercise(source, gate, patched):
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory)
        tools = home/'tools'
        tools.mkdir()
        cache = home/'.cache'
        cache.mkdir()
        check = tools/'check.sh'
        check.write_bytes(source.read_bytes())
        check.chmod(0o700)
        if patched:
            patch = REPO/'docs/notes/wezterm-build-waits.patch'
            sp.run(['patch', '--batch', '--fuzz=0', '-p1', '-i', patch], cwd=home,
                   check=True)
        memory = home/'meminfo'
        memory.write_text('MemAvailable: 9000000 kB\n')
        # Use private locks, stub Zig, short sleeps and synthetic memory.
        for name, body in {
            'wow-gate': gate.read_text().replace('/proc/meminfo', str(memory)),
            'sleep': '#!/bin/bash\nexec /bin/sleep .05\n',
            'zig': '''#!/bin/bash
[[ $2 != -h ]] || { echo -Drerun-tests; exit 0; }
echo "$JOB" >> "$HOME/order"
while [[ ! -f "$HOME/$JOB.ok" ]]; do /bin/sleep .02; done
if [[ $JOB == warning ]]; then echo '(warn): bad'; fi
''',
        }.items():
            (home/name).write_text(body)
            (home/name).chmod(0o700)
        config = home/'.claude/bin'
        config.mkdir(parents=True)
        roster = config/'cc-roster'
        roster.write_text('#!/bin/bash\nexit 0\n')
        roster.chmod(0o700)
        jobs = {}
        env = dict(HOME=directory, PATH=f'{home}:/usr/bin:/bin',
                   WOW_GATE=str(home/'wow-gate'), MEIOSIM_MEMINFO=str(memory),
                   TMPDIR=directory, GIT_CEILING_DIRECTORIES=str(home.parent))

        def snapshot():
            return sp.check_output([REPO/'bin/cc-codex', 'coord', 'builds'],
                                   cwd=home, env=env, text=True)

        def observe(text):
            until(lambda: text in snapshot())

        def start(name, *args):
            with (home/name).open('w') as log:
                jobs[name] = sp.Popen([check, *args], cwd=home, env=dict(env, JOB=name),
                                      start_new_session=True, stdout=log, stderr=log)

        def finish(name, code=0):
            (home/(name+'.ok')).touch()
            assert jobs[name].wait(4) == code, (home/name).read_text()

        def order():
            return (home/'order').read_text().split() if (home/'order').exists() else []

        def logged(name, text):
            until(lambda: text in (home/name).read_text())

        try:
            start('a')
            until(lambda: order() == ['a'])
            start('b')
            until(lambda: order() == ['a', 'b'])
            start('old')
            logged('old', 'waiting for a meiosim')
            observe('Visible checks 3, waiting 1, building 2')
            start('heavy', '--ci')
            if not patched:
                logged('old', 'heavy run goes first')
                finish('a')
                finish('b')
                until(lambda: len(order()) == 3)
                assert order()[2] == 'heavy'
                finish('heavy')
                finish('old')
                print('Original reproduced', order())
                return
            logged('heavy', 'admission')
            start('new')
            logged('new', 'admission')
            out = snapshot()
            assert out.count('wait admission') == 2, out
            assert (home/'old').read_text().count('waiting for a meiosim') == 1
            finish('a')
            until(lambda: len(order()) == 3)
            assert order()[2] == 'old'
            finish('b')
            memory.write_text('MemAvailable: 4000000 kB\n')
            finish('old')
            logged('heavy', 'waits for 6500')
            assert len(order()) == 3
            observe('ci wait memory')
            memory.write_text('MemAvailable: 9000000 kB\n')
            until(lambda: len(order()) == 4)
            assert order()[3] == 'heavy'
            assert all(p.exists() for p in (cache/'wow-gate.lock.info',
                                             cache/'wow-gate.2.lock.info'))
            finish('heavy')
            finish('new')
            start('warning')
            finish('warning', 1)
            assert 'counts as a failure' in (home/'warning').read_text()
            print('Proposed order, memory wait, both slots and warning failure', order())
        finally:
            for job in jobs.values():
                if job.poll() is None:
                    os.killpg(job.pid, signal.SIGKILL)
                    job.wait()


if __name__ == '__main__':
    for patched in (False, True):
        exercise(Path(sys.argv[1]), Path(sys.argv[2]), patched)
