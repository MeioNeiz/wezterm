"""A window that has been open since before a change moves to the new version by itself, in its
own terminal and process: same thread, draft kept. Only once the new version has drawn a
sample, and while nobody is using the window. /restart does it now. A part of t3_ui.App"""
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

from t3_bang import keep_drains

HERE = Path(__file__).resolve().parent
LOOK, SETTLED = 2, 5  # s between looks, and how long the files must have been left alone
QUIET, QUIET_DRAFT = 5, 25  # s without a key, without and with something in the box
SAID = 'CC_T3_UI_UPDATED'
BEFORE = 'CC_T3_UI_BEFORE'  # the thread ctrl-g goes back to
HELD = 'CC_T3_UI_HELD'  # the draft's lock, open across a restart


def own_files():
    """What a window runs. Fixed from its start: some of it is only loaded later, and a list
    that grows would look like a change and restart the window for ever"""
    files, todo = set(), [HERE/'t3_ui.py']
    while todo:
        path = todo.pop()
        if path in files or not path.exists():
            continue
        files.add(path)
        # What others load later belongs to jobs a window hardly does
        inside = r'\s*' if path.name == 't3_ui.py' else ''
        for name in re.findall(rf'^{inside}(?:import|from) (\w+)', path.read_text(), re.M):
            todo.append(HERE/f'{name}.py')
    return sorted(files)


def stamp(files):
    found = []
    for path in files:
        try:
            s = path.stat()
            found.append((str(path), s.st_mtime_ns, s.st_size))
        except OSError:
            found.append((str(path), 0, 0))
    return found


def works():
    """Whether the version on disk starts and draws, '' or what it said"""
    try:
        got = subprocess.run([sys.executable, '-B', str(HERE/'t3_ui.py'), '--check'],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        return str(error)
    return '' if got.returncode == 0 else (got.stderr.strip().splitlines() or ['failed'])[-1]


def check():
    """cc-t3-ui --check"""
    import tempfile

    import t3_demo
    import t3_diff  # noqa: F401
    import t3_new  # noqa: F401
    import t3_ui
    with tempfile.TemporaryDirectory() as cache:
        app = t3_ui.App(t3_demo.Demo(), t3_demo.demo_id('claude'), mail=True)
        app.cache_root, app.demo, app.link = cache, True, True
        app.client.subscribe('shell', '', {})
        while not app.events.empty():
            _, name, event = app.events.get()
            app.on_t3(name, event)
        app.size = (30, 100)
        if not app.thread or not any(row.strip() for row in app.frame(30, 100)):
            sys.exit('it draws nothing')
        app.leave()


class Update:
    def setup_update(self):
        self.new_files = own_files()
        self.new_version = stamp(self.new_files)
        self.new_looked = self.touched = time.monotonic()
        self.new_found = self.new_found_at = self.new_refused = None
        self.new_here = self.new_checking = self.new_ready = False
        self.restart_asked = self.restarting = False
        # Not every window at the same moment: each logs in to T3 again
        self.new_spread = random.uniform(0, 4)

    def ask_restart(self):
        if self.commands_on:
            self.say('A command still runs · esc stops it, then /restart')
            return
        self.restart_asked, self.new_refused = True, None
        self.say('Restarting this window. The agent carries on', 30)
        self.try_out(stamp(self.new_files))

    def try_out(self, files):
        self.new_checking = True

        def done(error):
            self.new_checking = False
            error = str(error) if error else ''
            if stamp(self.new_files) != files:
                return  # still being written: the next look finds it
            if error:
                self.new_refused = files
                if self.restart_asked:
                    self.restart_asked = False
                    self.say(f'Not restarted, the new version does not start: {error}', 20)
            else:
                self.new_ready = True
        self.list_do(works, done)

    def safe(self):
        """Nothing under way that a new process would not find again"""
        t = self.thread
        return bool(t and t.loaded and not (
            self.going or self.for_now() or self.starting or self.sending or self.taking or self.lost or self.posting or self.later or
            self.changing or self.early or self.recall or self.keys.buffer or
            self.search or self.seek or  # after it their enter would send what is in the box
            self.edit_asked or self.outside or self.on_worker or self.commands_on or
            self.image_reads or self.image_fetching) and
            self.client.link_up.is_set())

    def unused(self, now):
        draft = self.editor.text.strip() or self.stash
        return now - self.touched > (QUIET_DRAFT if draft else QUIET) + self.new_spread and \
            self.follow and self.editor.mode in ('', 'INSERT') and not (
            self.focus or self.rewind or self.usage or self.panel or self.picker or self.help or
            self.review or self.sel or self.search or self.seek or self.recipient or self.show_mail or
            self.expanded or
            self.addressing is not None or self.frozen is not None or self.identity is not None)

    def update(self, now):
        """From the loop. Ends it once it is time"""
        if self.new_here and self.thread and self.thread.loaded:
            self.new_here = False  # opening a thread clears what was said before
            self.say('Now on the newest version', 4)
        if self.demo or self.new_checking:
            return
        if self.new_ready:
            if self.safe() and (self.restart_asked or self.unused(now)):
                self.restarting, self.running = True, False
            return
        if now - self.new_looked < LOOK:
            return
        self.new_looked, files = now, stamp(self.new_files)
        if files != self.new_found:
            self.new_found, self.new_found_at = files, now
        elif self.restart_asked or files not in (self.new_version, self.new_refused) and \
                now - self.new_found_at >= SETTLED:
            self.try_out(files)

    def replace(self, base=None):
        """The same process from its first line, so its pane and its record stay its own"""
        os.environ[SAID] = '1'
        if self.previous:
            os.environ[BEFORE] = self.previous
        if self.drafts.mine:
            # However long the start takes, no other window on the thread finds it free
            os.environ[HELD] = str(self.drafts.lock.fileno())
            os.set_inheritable(self.drafts.lock.fileno(), True)
        keep_drains()
        words = [self.thread.id] + ['--pick'] * (self.remember is None) + \
            (['--base', base] if base else [])
        os.execv(sys.executable, [sys.executable, '-B', sys.argv[0], *words])
