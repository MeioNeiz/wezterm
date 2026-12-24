"""The message box in your own editor: ctrl-x ctrl-e, as Claude Code has it. A part of t3_ui.App.

The editor has the terminal until it ends. The window goes on listening to T3 behind it, but
reads no keys and draws nothing. The box keeps its text all the while: it changes once the
editor has ended well, in one step that undo takes back."""
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import tty
from pathlib import Path

from t3_client import T3Error
from t3_images import MARK, WEEK, spelled
from t3_setup import SURE
from t3_view import CONTROL

# 1002: drags too, for t3_select
CAPTURE = '\x1b[?1002h\x1b[?1006h'
RELEASE = '\x1b[?1006l\x1b[?1002l'
ENTER = '\x1b[?1049h\x1b[?2004h' + CAPTURE
# The last picture stays until the editor draws its own
AWAY = RELEASE + '\x1b[?2004l\x1b[?25h\x1b[0m'
LEAVE = AWAY + '\x1b[?1049l'
IMAGE = re.compile(r'\[Image (\d{1,4})\]')
NAMES = 'VISUAL', 'EDITOR', 'PATH'
PATIENCE = 1  # s an editor has to end by itself, then once more for each signal
MINE = 'cc-t3-ui:'  # before each answer: rc files print things too


def from_shell(env):
    """What only the shell's rc files say: a pane is mostly started without a shell"""
    ask = ' '.join(f"printf '\\n{MINE}%s=%s\\n' {n} \"${n}\";" for n in NAMES)
    try:
        # In a session of its own it cannot take the terminal, as an interactive one would
        said = subprocess.run([env.get('SHELL') or 'sh', '-ic', ask], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
                              start_new_session=True).stdout
    except subprocess.TimeoutExpired as late:
        said = late.stdout
    except OSError:
        said = b''
    rows = re.findall(f'^{MINE}(\\w+)=(.+)$', (said or b'').decode('utf-8', 'replace'), re.M)
    return dict(rows)


def own_editor():
    """(the command, its environment)"""
    env = dict(os.environ)
    for ask in (False, True):
        if ask:
            env.update(from_shell(env))
        try:
            words = shlex.split(env.get('VISUAL') or env.get('EDITOR') or ask and 'vi' or '')
        except ValueError as error:
            raise T3Error(f'$VISUAL cannot be read: {error}')
        if words and shutil.which(words[0], path=env.get('PATH')):
            return words, env
    raise T3Error(f'{words[0]} is not there · set VISUAL in your shell')


class Outside:
    def setup_outside(self):
        self.terminal = None  # its modes before the window
        self.edit_asked = None  # for which box
        self.edits_with = None
        self.outside = None  # the editor that has the terminal

    def edit_key(self, kind, value):
        """True when it was ctrl-x ctrl-e. In the panel ctrl-x has nothing else to do"""
        box = self.front_box()
        if kind != 'key' or not box:
            return False
        if self.panel and value == 'c-x':
            self.crossed = time.monotonic()
            return True
        if value != 'c-e' or time.monotonic() - self.crossed >= 1:
            return False
        self.crossed = 0
        if not self.panel:
            self.sidebar = not self.sidebar
        if self.starting or self.going:
            self.say('Not now: the thread is only being made')
        elif self.panel or not self.only_reads():
            self.edit_asked = box
            if not self.edits_with:
                self.say('Asking your shell for its editor…', 6)
                self.apart(own_editor, self.found_editor)
        return True

    def found_editor(self, got):
        self.notice = ''
        if isinstance(got, Exception):
            self.edit_asked = None
            self.say(f'No editor: {got}', 8)
        else:
            self.edits_with = got

    def mind_outside(self, fd):
        """From the loop, so that keys read together with ctrl-e are in the text already"""
        if self.outside:
            if self.outside['child'].poll() is not None:
                self.come_back(fd)
        elif self.edit_asked and self.edits_with and not self.image_reads and \
                self.keys.buffer in (b'', b'\x1b'):
            self.keys.buffer = b''  # an esc behind it was for the editor, and stops nothing here
            box, self.edit_asked = self.edit_asked, None
            if box is self.front_box() and not (self.starting or self.going):
                self.go_outside(fd)

    def go_outside(self, fd):
        box, (words, env) = self.front_box(), self.edits_with
        name, had = Path(words[0]).name, box.text
        self.save()
        self.save_words()
        try:
            path = self.edits_folder()/'message.md'
            # The last line ended, as editors leave it: closed as it was it comes back the same
            path.write_text(had and spelled(had) + '\n', 'utf-8', 'replace')
        except OSError as error:
            self.say(f'No editor: {error}', 8)
            return
        self.say(f'In {name} · close it to come back', 5)
        self.paint()
        os.write(sys.stdout.fileno(), AWAY.encode())
        termios.tcsetattr(fd, termios.TCSADRAIN, self.terminal)
        # Until the editor has set the terminal to its liking ctrl-c goes to the window as well
        for key in (signal.SIGINT, signal.SIGQUIT):
            signal.signal(key, lambda *_: None)
        where = self.running_in()[1]
        self.outside = dict(box=box, panel=self.panel, had=had, path=path, name=name, child=None)
        try:
            self.outside['child'] = subprocess.Popen(
                [*words, str(path)], env=env, cwd=where if where and os.path.isdir(where) else None)
        except OSError as error:
            self.come_back(fd, str(error))

    def edits_folder(self):
        """A new one, and not in /tmp: what a killed editor leaves there outlives a restart"""
        root = self.cache_folder()/'edits'
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for old in root.iterdir():
            if time.time() - old.stat().st_mtime > WEEK:
                shutil.rmtree(old, ignore_errors=True)
        return Path(tempfile.mkdtemp(dir=root))

    def come_back(self, fd, why=''):
        tty.setraw(fd, termios.TCSAFLUSH)
        os.write(sys.stdout.fileno(), ENTER.encode())
        self.mouse, self.screen, self.title, self.notice = True, [], None, ''
        self.dirty, self.touched = True, time.monotonic()
        self.last_key = self.touched
        # The enter that ended the editor may still be held down
        self.brought = self.touched + SURE
        self.take_edited(why)

    def take_edited(self, why='', ending=False):
        """ending: the window goes too, so what is kept has to be where it is saved from"""
        e, text = self.outside, self.edited()
        code = e['child'].returncode if e['child'] else 1
        failed, left = code != 0 or text is None, ''
        if failed:
            text, left = self.rescued(text)
        self.outside = None
        for key, how in (signal.SIGINT, signal.default_int_handler), \
                (signal.SIGQUIT, signal.SIG_DFL):
            signal.signal(key, how)
        if not left:
            shutil.rmtree(e['path'].parent, ignore_errors=True)
        box, had = e['box'], e['had']
        if failed:
            why = why or (f'it ended with {code}' if code else 'its file is gone')
            words = '\n'.join(filter(None, (text if text != had else '', left)))
            if words and ending and e['panel']:
                box.become('\n'.join(filter(None, (box.text, words))))
            elif words:
                box.killed = words
                if not e['panel']:
                    self.clear(words)
                why += ' · ctrl-y has what was written there'
            self.say(f'{e["name"]}: {why} · the text here is as it was', 8)
            return
        if not e['panel'] and (box is not self.editor or box.text != had):
            # Something that was not sent has come back to it meanwhile
            box = self.editor
            if box.text.strip():
                self.clear(box.text)
                self.say('Something else came to the box meanwhile · up brings it back', 8)
        if text == box.text:
            return
        if had.strip() and not text.strip():
            box.killed = had
            if not e['panel']:
                self.clear(had)
            self.say('Emptied · ctrl-y brings it back')
        box.become(text)

    def rescued(self, text):
        """An editor that is killed leaves unsaved text beside the file: nano as text, vim in a
        form only vim reads. (the text, words about the rest)"""
        e = self.outside
        saved = e['path'].with_name(e['path'].name + '.save')
        text = self.edited(saved) or text
        saved.unlink(missing_ok=True)
        try:
            more = any(p != e['path'] for p in e['path'].parent.iterdir())
        except OSError:
            more = False
        return text, f'[{e["name"]} left unsaved text in {e["path"].parent}]' * more

    def edited(self, path=None):
        """What the file says now, with the images as the box has them. None without a file"""
        e = self.outside
        try:
            text = (path or e['path']).read_text('utf-8', 'replace')
        except OSError:
            return None
        marks = MARK.findall(e['had'])
        text = CONTROL.sub('', MARK.sub('\ufffd', text.removesuffix('\n')))
        return IMAGE.sub(lambda m: marks[int(m[1]) - 1] if 0 < int(m[1]) <= len(marks) else m[0],
                         text)

    def half_edited(self):
        """What is saved there so far, for the disk: this process may end before the editor"""
        text = self.outside and self.edited()
        return text if text and text != self.outside['had'] else ''

    def end_outside(self):
        """The window ends first, and nobody would be left to read the file"""
        child = self.outside and self.outside['child']
        if not child:
            return
        self.save()  # the terminal may not wait for the rest
        self.save_words()
        # A terminal that closes has told the editor too, and a second signal within some 0.1 s
        # makes vim delete its swap file, with the unsaved text in it
        for end in (lambda: None, child.terminate, child.kill):
            end()
            try:
                child.wait(PATIENCE)
                break
            except subprocess.TimeoutExpired:
                pass
        self.take_edited(ending=True)
