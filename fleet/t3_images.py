"""Images in the message box. A part of t3_ui.App.

In a text an image is one character, so what keeps, moves or deletes text does the same to it:
drafts, the queue, undo, vim. It is shown and sent as [Image 1], counted in its own message.
The picture is a file in the cache, in a folder named by that character."""
import base64
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

from t3_client import T3Error

FIRST, LAST = 0x108000, 0x10fffd  # for private use, and above what icon fonts take
MARK = re.compile(f'[{chr(FIRST)}-{chr(LAST)}]')
LARGEST = 10 * 1024 * 1024  # T3 refuses more, and does not say why
WEEK = 7 * 24 * 3600
INSTEAD = '.instead'  # in its folder: what a text gets for it, unless that is one picture
SUFFIXES = ('.png', '.jpg', '.jpeg', '.gif', '.webp')
STARTS = ((b'\x89PNG\r\n\x1a\n', 'png'), (b'\xff\xd8\xff', 'jpeg'), (b'GIF8', 'gif'))
# wsl/wezterm. It finds the Windows desktop's session: any other has a clipboard of its own
WINDOWS = Path.home()/'.claude/bin/wezterm'
ON_MAC = sys.platform == 'darwin'
CLIPBOARD = '''$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$d = %s
function say($kind, $bytes) {
  [Console]::Out.WriteLine($kind + ' ' + [Convert]::ToBase64String($bytes)) }
if (-not $d) { 'none' }
elseif ($d.GetDataPresent('FileDrop')) {
  foreach ($f in $d.GetData('FileDrop')) { say 'file' ([Text.Encoding]::UTF8.GetBytes($f)) } }
elseif ($d.GetDataPresent('PNG') -and $d.GetData('PNG') -is [IO.MemoryStream]) {
  say 'image' $d.GetData('PNG').ToArray() }
elseif ($d.GetDataPresent('Bitmap', $true)) {
  $m = New-Object IO.MemoryStream
  $d.GetData('Bitmap', $true).Save($m, [Drawing.Imaging.ImageFormat]::Png)
  say 'image' $m.ToArray() }
elseif ($d.GetDataPresent('UnicodeText', $true)) { 'text' }
else { 'none' }'''
# The same lines from a Mac. Files first: beside a file Finder puts its icon, as a picture
MAC = '''ObjC.import('AppKit')
const p = $.%s, out = []
const b64 = d => ObjC.unwrap(d.base64EncodedStringWithOptions(0))
for (const i of ObjC.unwrap(p.pasteboardItems) || []) {
  const u = ObjC.unwrap(i.stringForType('public.file-url'))
  if (u) out.push('file ' + b64($($.NSURL.URLWithString(u).path).dataUsingEncoding(4))) }
if (!out.length) {
  let d = p.dataForType('public.png')
  if (d.isNil()) {
    const t = p.dataForType('public.tiff')
    const m = t.isNil() ? t : $.NSBitmapImageRep.imageRepWithData(t)
    if (!m.isNil()) d = m.representationUsingTypeProperties(4, $({})) }
  out.push(!d.isNil() ? 'image ' + b64(d)
    : p.stringForType('public.utf8-plain-text').isNil() ? 'none' : 'text') }
out.join('\\n')'''


def spelled(text, before=0, look='', end=''):
    """As it is shown and sent. before: the images that come earlier in the message"""
    count = itertools.count(before + 1)
    return MARK.sub(lambda m: f'{look}[Image {next(count)}]{end}', text)


def marked(text, marks):
    """The other way. T3's own app has no words in the text for an image"""
    text = MARK.sub('\ufffd', text)
    for n, mark in enumerate(marks, 1):
        word = f'[Image {n}]'
        text = text.replace(word, mark, 1) if word in text else f'{text} {mark}'.lstrip()
    return text


def kind_of(data):
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    return next((kind for start, kind in STARTS if data.startswith(start)), '')


def size(n):
    return f'{n / 1024 / 1024:.1f} MB' if n >= 1024 * 1024 else f'{max(n // 1024, 1)} KB'


# the files

def reserve(folder):
    """A character for one more. Making its folder is what keeps other windows off it"""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    last = max((int(p.name, 16) for p in folder.iterdir() if re.fullmatch('[0-9a-f]{4}', p.name)),
               default=-1)
    room = range(LAST - FIRST + 1)
    for n in itertools.chain(room[last + 1:], room[:last + 1]):
        try:
            (folder/f'{n:04x}').mkdir(mode=0o700)
            return chr(FIRST + n)
        except FileExistsError:
            pass
    raise T3Error('too many images are kept')


def fits(name, n):
    if n > LARGEST:
        raise T3Error(f'{name} is {size(n)} and T3 takes {size(LARGEST)}')


def store(folder, mark, name, data):
    fits(name, len(data))
    if not kind_of(data):
        raise T3Error(f'{name} is not a png, jpeg, gif or webp image')
    # A file's name has 255 bytes at most
    name = re.sub(r'[/\x00-\x1f\x7f]', '_', name).encode('utf-8', 'replace')[-200:].decode(
        'utf-8', 'ignore')
    put(place_of(folder, mark)/(name if name.strip('. ') and name != INSTEAD else 'image'), data)


def put(path, data):
    part = path.parent.with_suffix('.part')
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as f:
        f.write(data)
    os.replace(part, path)


def place_of(folder, mark):
    return folder/f'{ord(mark) - FIRST:04x}'


def picture(folder, mark):
    try:
        return next((p for p in place_of(folder, mark).iterdir() if p.name != INSTEAD), None)
    except OSError:
        return None


def stored(folder, mark):
    """(name, picture), None without one"""
    try:
        path = picture(folder, mark)
        return path and (path.name, path.read_bytes())
    except OSError:
        return None


def meant(folder, text, reading=()):
    """A text from before its images were read, with what has come in their place since"""
    def words(m):
        try:
            return m[0] if m[0] in reading else (place_of(folder, m[0])/INSTEAD).read_text()
        except OSError:
            return m[0]
    return MARK.sub(words, text)


def tidy(folder):
    """What was sent, or taken out of the box, goes a week after it came"""
    old = [p for p in folder.iterdir() if time.time() - p.stat().st_mtime > WEEK]
    if not old:
        return
    texts = ''.join(p.read_text() for p in folder.parent.glob('*.json'))
    used = {json.loads(f'"{c}"') for c in re.findall(r'\\udb[ef].\\ud[c-f]..', texts)}
    # A draft that was not opened since has only the one that several files came in place of
    used |= {c for mark in used for c in meant(folder, mark)}
    for path in old:
        if path.suffix:
            path.unlink(missing_ok=True)
        elif chr(FIRST + int(path.name, 16)) not in used:
            shutil.rmtree(path, ignore_errors=True)


# where they come from

def local(path):
    """The path here of one as Windows, a browser or a shell writes it"""
    if path.startswith('file:'):
        url = urlsplit(path)
        path = unquote(url.path)
        if url.netloc not in ('', 'localhost'):
            path = f'//{url.netloc}{path}'
        elif re.match(r'/[A-Za-z]:/', path):
            path = path[1:]
    if re.match(r'[A-Za-z]:[\\/]|\\\\', path):
        path = path.replace('\\', '/')
        drive = re.match(r'([A-Za-z]):(/.*)', path)
        path = f'/mnt/{drive[1].lower()}{drive[2]}' if drive else path
    else:
        path = re.sub(r'\\(.)', r'\1', path)
    return Path(os.path.expanduser(re.sub(r'(?i)^//wsl(\.localhost|\$)/[^/]+/', '/', path)))


def image_paths(text):
    """[(as written, the file)] when that is all there is in it, else []"""
    text = text.strip()
    if len(text) > 8000 or not re.match(r'''["']?(/|~/|file:|[A-Za-z]:[\\/]|\\\\)''', text):
        return []

    def files(words):
        found = [(word, local(word.strip('"\''))) for word in words]
        return found if all(p.suffix.lower() in SUFFIXES and p.is_absolute() and
                            os.path.isfile(p) for _, p in found) else []
    # One with blanks in it and no quotes around it
    return '\n' not in text and files([text]) or \
        files(re.findall(r'''"[^"\n]+"|'[^'\n]+'|(?:\\.|\S)+''', text))


def from_file(path):
    try:
        fits(path.name, path.stat().st_size)
        return path.name, path.read_bytes()
    except OSError as error:
        raise T3Error(f'{path.name}: {error.strerror}') from None


def from_clipboard():
    """What ctrl-v takes, and never anything else: the clipboard may hold a password"""
    if ON_MAC:
        ask = ['/usr/bin/osascript', '-l', 'JavaScript', '-e',
               MAC % 'NSPasteboard.generalPasteboard']
    elif WINDOWS.exists():
        script = CLIPBOARD % '[Windows.Forms.Clipboard]::GetDataObject()'
        ask = [WINDOWS, '--desktop-toast', '-NoProfile', '-NonInteractive', '-STA',
               '-EncodedCommand', base64.b64encode(script.encode('utf-16-le')).decode()]
    else:
        raise T3Error('ctrl-v takes an image from Windows or a Mac only · '
                      'drop its file or paste its path')
    try:
        got = subprocess.run(ask, stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        got = None
    rows = [row.split(' ') for row in got.stdout.decode('ascii', 'ignore').splitlines() if row] \
        if got and not got.returncode else []
    if not rows:
        raise T3Error(('The Mac' if ON_MAC else 'Windows') +
                      ' did not give the clipboard, ctrl-v tries again')
    if rows[0][0] == 'file':
        names = [base64.b64decode(row[1]).decode() for row in rows]
        paths = [Path(n) if ON_MAC else local(n) for n in names]
        return [from_file(p) for p in paths if p.suffix.lower() in SUFFIXES] or \
            no_image(f'only {paths[0].name}')
    if rows[0][0] == 'image':
        return [(time.strftime('clipboard-%H%M%S.png'), base64.b64decode(rows[0][1]))]
    paste = 'cmd-v' if ON_MAC else 'ctrl-shift-v'
    no_image(f'only text: {paste} pastes it' if rows[0][0] == 'text' else '')


def no_image(but):
    raise T3Error('no image on the clipboard' + (', ' if but else '') + but)


class Images:
    def setup_images(self):
        # By their character: those still being read, why not
        self.image_reads, self.image_failed = {}, {}
        self.image_known = {}  # those of earlier messages, by T3's id
        self.image_fetching = False  # those of queued messages, to take these back

    def images_folder(self):
        return self.cache_folder()/'images'

    def image_box(self):
        """Whether what is typed now goes into a message for this thread or a new one"""
        return bool(self.front_box()) and (bool(self.panel) or not self.recipient)

    def add_image(self, fetch, instead='', quiet=False):
        """Its character, at once. fetch() gives [(name, picture)] on a thread of its own, and
        `instead` is what the text gets back when it cannot"""
        folder = self.images_folder()
        try:
            mark = reserve(folder)
            if instead:
                put(place_of(folder, mark)/INSTEAD, instead.encode())
        except (OSError, T3Error) as error:
            self.say(f'no image: {error}', 12)
            return instead
        ready = self.image_reads[mark] = threading.Event()

        def run():
            became, words = instead, ''
            try:
                got = fetch()
                marks = [reserve(folder) for _ in got] if got[1:] else [mark]
                for m, (name, data) in zip(marks, got):
                    store(folder, m, name, data)
                # A draft that is not open now gets it from there
                if got[1:]:
                    put(place_of(folder, mark)/INSTEAD, ' '.join(marks).encode())
                else:
                    (place_of(folder, mark)/INSTEAD).unlink(missing_ok=True)
                became = ' '.join(marks)
                words = '' if quiet else ' · '.join(f'{name}, {size(len(d))}' for name, d in got)
                tidy(folder)
            except Exception as error:
                if became == instead:
                    words = self.image_failed[mark] = str(error)
            self.post(('done', lambda _: self.image_read(mark, became, words), None))
            ready.set()
        threading.Thread(target=run, daemon=True).start()
        return mark

    def image_read(self, mark, became, words):
        """Several files on the clipboard, or no image: the text changes wherever it is by now"""
        del self.image_reads[mark]
        if words:
            self.say(words, 12 if mark in self.image_failed else 4)
        if became == mark:
            return

        def new(text):
            return text.replace(mark, became) if isinstance(text, str) else text
        for e in (self.editor, self.panel and self.panel['text']):
            if e:
                e.swap(mark, became)
        p = self.panel or {}
        p.update({k: new(p[k]) for k in ('before', 'recalled') if k in p},
                 laid=[new(x) for x in p.get('laid', ())])
        for name in ('stash', 'before', 'recalled', 'taken', 'cold', 'unsent'):
            setattr(self, name, new(getattr(self, name)))
        self.early = self.early and (new(self.early[0]), self.early[1])
        self.cleared = [[n, new(text)] for n, text in self.cleared]
        for m in self.sending:
            m['text'] = new(m['text'])

    def read_since(self, kept):
        """A draft from the disk, as it would be had it been open while its images were read"""
        def new(v):
            if isinstance(v, str):
                return meant(self.images_folder(), v, self.image_reads)
            if isinstance(v, list):
                return [new(x) for x in v]
            return {k: new(x) for k, x in v.items()} if isinstance(v, dict) else v
        text, at = kept.get('draft'), kept.get('at')
        if isinstance(text, str) and isinstance(at, int):
            kept = dict(kept, at=len(new(text[:at])))
        return new(kept)

    def take_image(self):
        """ctrl-v"""
        if self.image_box():
            self.say('Reading the clipboard…', 15)
            self.key('paste', self.add_image(from_clipboard))
        elif self.recipient or self.focus:
            self.say('A message to an agent cannot have an image · esc back to this thread'
                     if self.recipient else
                     'An answer cannot have an image · tab to the message box first')

    def dropped(self, text):
        """A paste, with image files as what they show"""
        return ' '.join(self.add_image(lambda path=path: [from_file(path)], word)
                        for word, path in image_paths(text)) or text

    # on their way, all but the last on the worker

    def once_read(self, text):
        """The text once all its images are there. Enter may come before them"""
        for mark in dict.fromkeys(MARK.findall(text)):
            ready = self.image_reads.get(mark)
            if ready and not ready.wait(20):
                raise T3Error('an image is still being read')
            if mark in self.image_failed:
                raise T3Error(self.image_failed[mark])
        return meant(self.images_folder(), text)

    def hand_over(self, tid, mid, text):
        """T3's attachments for a message"""
        out = []
        for n, mark in enumerate(MARK.findall(text), 1):
            got = stored(self.images_folder(), mark)
            if not got:
                raise T3Error(f'[Image {n}] is gone · delete it and add it again')
            out.append((got[0], 'image/' + kind_of(got[1]), got[1]))
        return self.client.persist(tid, mid, out) if out else []

    def fetch_back(self, rows):
        """For take_back(), which goes on once the images are here: T3 has let go of nothing yet,
        and what take_back() puts on disk has their characters"""
        t, self.image_fetching = self.thread, True

        def done(result):
            self.image_fetching = False
            if self.thread is not t:
                return
            here, why = ([], result) if isinstance(result, Exception) else result
            if why:
                self.say(f'not taken back: {why}')
            if here:
                self.take_back(here)
        self.do(lambda: self.fetched(rows), done)

    def fetched(self, rows, seconds=20):
        """(those of the queued messages whose images came, all of them in that time, why not
        the others)"""
        here, why, end = [], None, time.monotonic() + seconds
        for run, m in rows:
            marks = []
            try:
                for a in m.get('attachments') or []:
                    left = end - time.monotonic()
                    if left <= 0:
                        raise T3Error('T3 took too long to give its images')
                    data = self.client.attachment(a['id'], left)
                    marks.append(reserve(self.images_folder()))
                    store(self.images_folder(), marks[-1], a['name'], data)
                here.append((run, dict(m, text=marked(m['text'], marks), attachments=[])))
            except (OSError, T3Error) as error:
                why = error
        return here, why

    def with_images(self, text, found=None):
        """An earlier message as it was sent. found: its attachments, of another thread"""
        if found is None:
            found = next((i.get('attachments') for i in reversed(self.thread.items())
                          if i['type'] == 'user_message' and self.is_typed(i, text)), None)
        marks = []
        for a in found or []:
            if a.get('type') == 'image':
                mark = self.image_known.get(a['id'])
                if not mark or mark not in self.image_reads and \
                        not picture(self.images_folder(), mark):
                    mark = self.image_known[a['id']] = self.add_image(
                        lambda a=a: [(a['name'], self.client.attachment(a['id']))],
                        f'[Image {len(marks) + 1}]', quiet=True)
                marks.append(mark)
        return marked(text, marks) if marks else text
