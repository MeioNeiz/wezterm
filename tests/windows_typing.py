"""Local WSL PTY timing. Review the installed startup files before running."""
from collections import defaultdict
from contextlib import contextmanager
from math import ceil
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import sys
import tempfile
import termios
from time import monotonic as now, sleep


SOURCE = Path.home()
KEYS = b"qjxvkbmwzyfhrp"
ESC = re.compile(rb"\x1b\].*?(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]", re.S)


def setup(home):
    for name in ('.profile', '.zprofile', '.zshenv', '.zshrc', '.nvm/nvm.sh'):
        target = home / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(SOURCE / name, target)
    shutil.copytree(SOURCE / '.nvm/alias', home / '.nvm/alias')
    for name in ('.local/bin', '.local/share/fzf-tab', '.nvm/versions'):
        target = home / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(SOURCE / name)
    return (home / '.zshrc').read_text()


@contextmanager
def terminal(home, argv):
    env = dict(HOME=str(home), PATH='/usr/local/bin:/usr/bin:/bin',
               LANG='C.UTF-8', TERM='xterm-256color', TERM_PROGRAM='WezTerm',
               TMPDIR=str(home), SHELL='/usr/bin/zsh')
    if argv[0] == '/usr/bin/zsh':
        env.update(WEZTERM_PANE='99999999')
    else:
        env.update(TMPDIR=str(home / 'tmp'), CODEX_HOME=str(home),
                   HTTPS_PROXY='http://127.0.0.1:1')
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home)
        termios.tcsetwinsize(0, (35, 120))
        os.execve(argv[0], argv, env)
    try:
        yield fd
    finally:
        os.killpg(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        os.close(fd)


def read(fd, timeout):
    if select.select([fd], [], [], timeout)[0]:
        return os.read(fd, 65536)
    return b''


def ready(fd, codex):
    data = b''
    deadline = now() + 5
    while now() < deadline:
        chunk = read(fd, .15)
        data += chunk
        if codex and b'\x1b[6n' in chunk:
            os.write(fd, b'\x1b[1;1R')
        visible = ESC.sub(b'', data)
        if not chunk and (b'Ask Codex' in visible if codex else
                          visible.rstrip().endswith((b'%', b'\x1b='))):
            break
    else:
        raise TimeoutError('No prompt')
    if termios.tcgetattr(fd)[3] & termios.ECHO:
        raise RuntimeError('Line discipline echo still enabled')
    return data


def measure(fd, interval, codex=False):
    result = []
    for key in KEYS:
        char = bytes([key])
        data = b''
        start = now()
        os.write(fd, char)
        while True:
            data += read(fd, .5)
            elapsed = now() - start
            if char in ESC.sub(b'', data):
                break
            if elapsed > 1:
                raise RuntimeError((char, data[-250:]))
        if codex and ESC.sub(b'', data).strip() != char:
            raise RuntimeError(('Unexpected Codex redraw', data[-250:]))
        result.append(elapsed * 1000)
        sleep(max(0, interval - elapsed))
    return result


def shell(home):
    rc = setup(home)
    if '/mnt/c/Windows' not in (home / '.zprofile').read_text():
        raise ValueError('Review the installed Windows PATH setup')
    linux = '\npath=(${path:#/mnt/*})\n'
    plain = rc.replace('source /usr/share/zsh-syntax-', '# disabled ')
    variants = {
        'installed': rc,
        'minimal': '',
        'linux-path': rc + linux,
        'no-highlight': plain,
        'neither': plain + linux,
        'argument': rc,
        'history-only': rc.replace('(history completion)', '(history)'),
    }
    if plain == rc or variants['history-only'] == rc:
        raise ValueError('Review installed plugins')
    samples = defaultdict(list)
    for i in range(5):
        names = list(variants)
        for name in names[::1 if i % 2 == 0 else -1]:
            (home / '.zshrc').write_text(variants[name])
            args = ['/usr/bin/zsh', '-fil' if name == 'minimal' else '-il']
            with terminal(home, args) as fd:
                ready(fd, False)
                if name == 'argument':
                    os.write(fd, b'echo ')
                    while read(fd, .1):
                        pass
                samples[name].extend(measure(fd, .025))
    report(samples)


def report(samples):
    print('case n p50_ms p95_ms p99_ms max_ms over_16.67ms')
    for name, sample in samples.items():
        values = sorted(sample)
        print(name, len(values), *(round(values[ceil(len(values)*p)-1], 3)
                                   for p in (.5, .95, .99, 1)),
              sum(x > 16.67 for x in values), flush=True)


def codex_home(home):
    (home / 'tmp').mkdir()
    (home / 'config.toml').write_text(f'''model_provider="fixture"
model="gpt-5.4"
check_for_update_on_startup=false
[model_providers.fixture]
name="Fixture"
base_url="http://127.0.0.1:1/v1"
wire_api="responses"
[projects."{home}"]
trust_level="trusted"
''')


def tui(home):
    codex_home(home)
    samples = defaultdict(list)
    for i in range(5):
        for ms in ((25, 80) if i % 2 == 0 else (80, 25)):
            with terminal(home, [shutil.which('codex'), '--no-daemon']) as fd:
                ready(fd, True)
                samples[f'codex-{ms}'].extend(measure(fd, ms / 1000, True))
    report(samples)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='typing-') as folder:
        (tui if '--codex' in sys.argv else shell)(Path(folder))
