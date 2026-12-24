"""An isolated T3 server for tests: the installed binary with its own HOME and data, a fake
claude, and a network namespace holding nothing but loopback, so neither Jacob's T3 nor the
internet can be reached. Call enter() first thing: it re-executes the test inside."""
import ctypes
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from contextlib import ExitStack
from functools import partial
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO/'fleet')]
from t3_client import Client, new_id, wait_until  # noqa: E402
from t3_view import Thread, cell  # noqa: E402

PORT = 4999
INSIDE = 'T3_TEST_NAMESPACE'


def claude_binary():
    found = sorted((Path.home()/'.local/share/claude/versions').glob('*'),
                   key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def codex_binary():
    """The standalone one: ~/.local/bin/codex may be a launcher that reads HOME"""
    found = sorted((Path.home()/'.codex/packages/standalone/releases').glob('*/bin/codex'),
                   key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


# The spawn and handover watchers deliberately double-fork and change sessions.
# PID 1 reaps them and exits with the test. Linux then removes every remaining
# process in this PID namespace, including detached watchers and fake_openai.
# Keep the test itself out of PID 1 so normal signal handling still works.
INIT = """import os, sys
test = os.fork()
if not test:
    os.execv(sys.executable, [sys.executable, '-B', *sys.argv[1:]])
while True:
    pid, status = os.wait()
    if pid == test:
        code = os.waitstatus_to_exitcode(status)
        sys.exit(code if code >= 0 else 128 - code)
"""


def enter():
    if os.getenv(INSIDE):
        return
    t3 = shutil.which('t3')
    if not (sys.platform == 'linux' and t3 and shutil.which('unshare')):
        sys.exit('skipped: needs Linux, t3 and unshare')
    # The launcher may read ~/.t3 to find the version: take the binary itself
    versions = sorted((Path.home()/'.t3/runtime/versions').glob('*/t3'))
    # --kill-child also tears down PID 1 if timeout kills unshare itself.
    args = ['unshare', '-rn', '--pid', '--mount-proc', '--kill-child',
            'sh', '-c', 'ip link set lo up && exec "$@"', 'sh',
            sys.executable, '-B', '-c', INIT, *sys.argv]
    os.execvpe('unshare', args,
               {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'LANG': 'C.UTF-8', INSIDE: '1',
                'T3_TEST_CODEX': str(codex_binary() or ''),
                'T3_TEST_CLAUDE': str(claude_binary() or ''),
                'T3_TEST_SQLITE': shutil.which('sqlite3') or '',
                'T3_TEST_BINARY': str(versions[-1] if versions else Path(t3).resolve())})


LIBC = ctypes.CDLL(None)


def with_the_test(parent, sig):
    """A test cut short, by a timeout say, never gets to close(), and T3 holds 300 MB"""
    # PR_SET_PDEATHSIG is not retroactive. Refuse to exec if already orphaned.
    if LIBC.prctl(1, sig, 0, 0, 0) or os.getppid() != parent:
        raise OSError('cannot tie child to test process')


class Server:
    codex = False

    def __init__(self, claude=False):
        self.claude = claude  # the real one, its model a script on loopback
        # unittest cannot register close until construction has succeeded.
        with ExitStack() as cleanup:
            self.setup(cleanup)
            self.cleanup = cleanup.pop_all()

    def setup(self, cleanup):
        self.tmp = tempfile.TemporaryDirectory()
        cleanup.callback(self.tmp.cleanup)
        self.root = r = Path(self.tmp.name)
        self.home, self.base, self.repo, self.bin = (r/n for n in ('home', 't3', 'repo', 'bin'))
        for d in (self.home, self.base, self.repo, self.bin, self.home/'.claude/sessions'):
            d.mkdir(parents=True)
        (self.bin/'t3').symlink_to(os.environ['T3_TEST_BINARY'])
        (self.bin/'claude').symlink_to(os.environ['T3_TEST_CLAUDE'] if self.claude else
                                       REPO/'tests/fixtures/fake_claude.py')
        self.env = {'HOME': str(self.home), 'PATH': f'{self.bin}:/usr/bin:/bin', 'TERM':
                    'xterm-256color', 'LANG': 'C.UTF-8', 'T3CODE_HOME': str(self.base),
                    'T3CODE_TELEMETRY_ENABLED': 'false',
                    'SSH_CONNECTION': 'test'}  # a click on a link opens no browser
        os.environ.update(self.env)
        git = ['git', '-C', self.repo, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid']
        subprocess.run([*git, 'init', '-q'], check=True)
        subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)
        self.process = self.model = None
        if self.claude:
            self.with_claude()
        if self.codex:
            self.with_codex()
        if self.model:
            cleanup.callback(self.model.wait)
            cleanup.callback(self.model.kill)
        cleanup.callback(self.down)
        self.up()
        subprocess.run(['t3', 'project', 'add', self.repo], check=True, stdout=subprocess.DEVNULL)
        self.client = Client(self.base, on_event=self.event)
        cleanup.callback(self.client.close)
        self.shell = {}
        self.threads = {}
        self.client.start()
        self.client.subscribe('shell', 'orchestration.subscribeShell', {})
        wait_until(lambda: self.shell)
        self.project = next(iter(self.shell['projects']))['id']

    def with_claude(self):
        for key, value in {'ANTHROPIC_BASE_URL': f'http://127.0.0.1:{PORT - 1}',
                           'ANTHROPIC_API_KEY': 'sk-ant-fake', 'DISABLE_AUTOUPDATER': '1',
                           'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1'}.items():
            self.env[key] = os.environ[key] = value
        self.model = subprocess.Popen(
            [sys.executable, '-B', REPO/'tests/fixtures/fake_anthropic.py', str(PORT - 1),
             self.home/'requests.log'], start_new_session=True,
            preexec_fn=partial(with_the_test, os.getpid(), signal.SIGKILL))

    def requests(self):
        """What the model was asked, each with the user's texts in it"""
        path = self.home/'requests.log'
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def with_codex(self):
        """The real Codex, its model a script on loopback"""
        (self.bin/'codex').symlink_to(os.environ['T3_TEST_CODEX'])
        (self.home/'.codex').mkdir()
        (self.home/'.codex/config.toml').write_text(
            f'model = "gpt-5.5"\nopenai_base_url = "http://127.0.0.1:{PORT - 1}/v1"\n'
            'check_for_update_on_startup = false\n[analytics]\nenabled = false\n')
        (self.home/'.codex/auth.json').write_text(
            json.dumps({'auth_mode': 'apikey', 'OPENAI_API_KEY': 'sk-fake'}))
        self.model = subprocess.Popen(
            [sys.executable, '-B', REPO/'tests/fixtures/fake_openai.py', str(PORT - 1)],
            start_new_session=True,
            preexec_fn=partial(with_the_test, os.getpid(), signal.SIGKILL))

    def codex_model(self):
        def ready():
            for p in self.client.call('server.getConfig', {})['providers']:
                if p['instanceId'] == 'codex' and p.get('status') == 'ready' and p.get('models'):
                    self.offer = p['models'][0]['slug']
                    return True
        assert wait_until(ready, 25, 0.3), 'T3 did not find Codex'
        return self.offer

    def up(self):
        with (self.root/'server.log').open('ab') as log:
            self.process = subprocess.Popen(
                ['t3', 'serve', '--host', '127.0.0.1', '--port', str(PORT), '--no-browser'],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                preexec_fn=partial(with_the_test, os.getpid(), signal.SIGTERM))
        record = self.base/'userdata/server-runtime.json'

        def ready():
            try:
                return json.loads(record.read_text())['pid'] == self.process.pid
            except (OSError, ValueError):
                return False
        assert wait_until(ready, 90), (self.root/'server.log').read_text()[-2000:]

    def down(self):
        if self.process is None or self.process.poll() is not None:
            return
        os.killpg(self.process.pid, signal.SIGTERM)
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait()

    def close(self):
        self.cleanup.close()

    def event(self, name, value):
        if name == 'shell' and value['kind'] == 'snapshot' and not self.shell:
            self.shell = value['snapshot']
        elif name in self.threads:
            self.threads[name].apply(value)

    def start(self, text, title, mode='full-access', codex=False):
        """A thread as the web app starts one"""
        got = self.client.call('orchestration.launchThread', {
            'commandId': new_id(), 'projectId': self.project, 'title': title,
            'creationSource': 'web', 'modelSelection': {
                'instanceId': 'codex' if codex else 'claudeAgent',
                'model': self.codex_model() if codex else 'claude-opus-5-6'},
            'runtimeMode': mode, 'interactionMode': 'default',
            'workspaceStrategy': {'type': 'root'},
            'initialMessage': {'messageId': new_id(), 'text': text, 'attachments': []}})
        return self.watch(got['threadId'])

    def watch(self, tid):
        t = self.threads[tid] = Thread(tid)
        self.client.subscribe(tid, 'orchestration.subscribeThread', {'threadId': tid})
        assert wait_until(lambda: t.loaded)
        return t

    def prompts(self, sid=None):
        path = self.home/'fake-claude.log'
        rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
        return [r['prompt'] for r in rows if 'prompt' in r and sid in (None, r['sid'])]

    def read(self, sid):
        """What Claude has in the conversation, by its transcript"""
        path = self.home/f'.claude/projects/fake/{sid}.jsonl'
        rows = path.read_text().splitlines() if path.exists() else []
        return [json.loads(x)['message']['content'] for x in rows]


class Screen:
    """Enough of a terminal for what the UI writes: positions, erases and text"""

    def __init__(self, h, w):
        self.resize(h, w)
        self.rest = ''
        self.modes = set()
        self.unknown = []

    def resize(self, h, w):
        self.h, self.w = h, w
        self.cells = [[' '] * w for _ in range(h)]
        self.y = self.x = 0

    def feed(self, text):
        text = self.rest + text
        i = 0
        while i < len(text):
            if text[i] == '\x1b':
                m = re.compile(r'\x1b(?:\[([0-?]*)([@-~])|\]([^\x07\x1b]*)(?:\x07|\x1b\\))').match(
                    text, i)
                if not m:
                    if len(text) - i < 200:
                        break
                    self.unknown.append(text[i:i + 20])
                    i += 1
                    continue
                if m[2]:
                    self.csi(m[1], m[2])
                i = m.end()
                continue
            ch, i = text[i], i + 1
            if ch < ' ':
                self.unknown.append(ch)
                continue
            n = cell(ch)
            if self.x + n > self.w:
                self.unknown.append(f'overflow row {self.y}')
                continue
            if n:
                self.cells[self.y][self.x] = ch
                if n == 2:
                    self.cells[self.y][self.x + 1] = ''
                self.x += n
        self.rest = text[i:]

    def csi(self, args, final):
        if final == 'H':
            y, x = (int(a or 1) for a in (args or '1;1').split(';'))
            self.y, self.x = min(y, self.h) - 1, min(x, self.w) - 1
        elif final == 'J':
            self.cells = [[' '] * self.w for _ in range(self.h)]
        elif final == 'K':
            self.cells[self.y][self.x:] = [' '] * (self.w - self.x)
        elif final in 'hl':
            (self.modes.add if final == 'h' else self.modes.discard)(args)

    def text(self):
        return '\n'.join(''.join(row).rstrip() for row in self.cells)


class Terminal:
    """The UI in a pseudo-terminal"""

    def __init__(self, *args, size=(30, 90), command=None, env=None):
        self.screen = Screen(*size)
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.environ.update(env or {})
            command = command or ['bash', str(REPO/'bin/cc-t3-ui'), *args]
            os.execvp(command[0], command)
        self.resize(*size)
        self.raw = b''
        self.code = None

    def resize(self, h, w):
        self.pump(0)
        self.screen.resize(h, w)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', h, w, 0, 0))

    def pump(self, wait=0.05):
        while self.fd is not None and select.select([self.fd], [], [], wait)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                data = b''
            if not data:
                os.close(self.fd)
                self.fd = None
                break
            self.raw = getattr(self, 'raw', b'') + data
            text = self.raw
            cut = len(text)
            while cut and cut > len(text) - 4:
                try:
                    self.screen.feed(text[:cut].decode())
                    break
                except UnicodeDecodeError:
                    cut -= 1
            self.raw = text[cut:]
            wait = 0

    def until(self, want, timeout=10):
        """Wait for a text, or for something true of the whole screen"""
        test = want if callable(want) else lambda s: want in s
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump()
            if test(self.screen.text()):
                return self.screen.text()
            if self.fd is None:
                break
        raise AssertionError(f'never saw {want!r}:\n{self.screen.text()}')

    def send(self, text):
        data = text.encode()
        while data:
            data = data[os.write(self.fd, data):]
            self.pump(0)

    def close(self, sig=None):
        if self.code is None:
            if sig:
                os.kill(self.pid, sig)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if self.fd is not None:
                    self.pump(0.05)
                pid, status = os.waitpid(self.pid, os.WNOHANG)
                if pid:
                    self.code = os.waitstatus_to_exitcode(status)
                    break
                time.sleep(0.02)
            else:
                os.kill(self.pid, signal.SIGKILL)
                os.waitpid(self.pid, 0)
                raise AssertionError('the UI did not exit')
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        return self.code


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server()
        cls.addClassCleanup(cls.server.close)

    def ui(self, *args, **kw):
        t = Terminal(*args, **kw)

        def end():
            if t.code is None:
                t.close(signal.SIGKILL)
        self.addCleanup(end)
        return t
