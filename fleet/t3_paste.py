"""Long pastes, shown as one line in the box and in the talk, as Claude Code does.

In an editor one is a single character of its own, so that every key takes it whole. That never
leaves the editor: its `text` always has the paste itself, and that is what is sent, put aside
and saved. So nothing can get lost here. The worst is a paste that is drawn in full.

A text that comes back, from the disk or from T3, is folded again by what a file knows of each
paste: how it starts, its length, a probe and its hash."""
import functools
import hashlib
import itertools
import json
import os
import re
import zlib

FIRST, LAST = 0x106000, 0x107fff  # for private use, below those of t3_images
FOLD = re.compile(f'[{chr(FIRST)}-{chr(LAST)}]')
LONG, LINES = 800, 3  # more than either, as in Claude Code
HEAD, MOST = 40, 1000

WHOLE, FOLDS = {}, {}  # a character's paste, and the other way. For as long as the window lives
# {(start, length, probe, hash)}, and its file with when that was read
KNOWN, BOOK = {}, [None, None]


def long(text):
    return len(text) > LONG or text.strip().count('\n') >= LINES


def fold(text):
    """Its character, or the text itself when there are none left"""
    if text not in FOLDS:
        if len(FOLDS) > LAST - FIRST:
            return text
        char = chr(FIRST + len(FOLDS))
        FOLDS[text], WHOLE[char] = char, text
    return FOLDS[text]


def unfold(raw):
    return FOLD.sub(lambda m: WHOLE.get(m[0], '\ufffd'), raw)


def label(whole, n):
    lines = whole.count('\n')
    return f'[Pasted text #{n}' + f' +{lines} line{"s" * (lines > 1)}' * bool(lines) + ']'


def probe(text, at, size):
    """Of some 40 characters spread over it. A log with a line of ==== in it has the start of
    another in thousands of places, too many to hash all of it at each"""
    return zlib.crc32(text[at:at + size:size // HEAD + 1].encode('utf-8', 'replace'))


def key_of(text):
    # T3 and the agents drop blanks at the ends
    text = text.strip()
    return text[:HEAD], len(text), probe(text, 0, len(text)), \
        hashlib.sha1(text.encode('utf-8', 'replace')).hexdigest()


def pasted(text):
    """One that was pasted just now"""
    key = key_of(text)
    if key[0] and key not in KNOWN:
        KNOWN[key] = True
        if BOOK[0]:
            try:
                with open(os.open(BOOK[0], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a') as f:
                    f.write(json.dumps(key) + '\n')
            except OSError:
                pass  # only how it is drawn after a restart
    return fold(text)


def follow(path):
    """Knows what is in the file, which every window adds to"""
    try:
        stamp = str(path), path.stat().st_mtime_ns
        if stamp == BOOK[1]:
            BOOK[0] = path
            return
        lines = path.read_text('utf-8', 'replace').splitlines()
    except OSError:
        BOOK[:] = path, None
        return
    BOOK[:] = path, stamp
    for line in lines[-MOST:]:
        try:
            head, size, some, digest = json.loads(line)
            KNOWN[str(head), int(size), int(some), str(digest)] = True
        except (ValueError, TypeError):
            pass
    if len(lines) > 2 * MOST:
        new = path.with_suffix(f'.{os.getpid()}')
        try:
            with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
                f.write('\n'.join(lines[-MOST:]) + '\n')
            os.replace(new, path)
        except OSError:
            pass


def refold(text):
    """A whole text with the pastes in it folded"""
    text = FOLD.sub('\ufffd', text)
    if not long(text):
        return text
    for key in sorted(KNOWN, key=lambda k: -k[1]):
        head, size, some, _ = key
        at = text.find(head) if head and size <= len(text) else -1
        while at >= 0:
            if probe(text, at, size) == some:
                part = text[at:at + size]
                if not FOLD.search(part) and key_of(part) == key and long(part):
                    text = text[:at] + fold(part) + text[at + size:]
            at = text.find(head, at + 1)
    return text


def shortened(text):
    """For the talk: a character in place of each paste, which user_block() draws as `labels`"""
    return _shortened(text, len(KNOWN)) if long(text or '') else FOLD.sub('\ufffd', text or '')


@functools.lru_cache(32)  # what is queued is drawn with every frame
def _shortened(text, known):
    return refold(text)


def labels(text, draw):
    """draw(label, whole) in place of each"""
    count = itertools.count(1)
    return FOLD.sub(lambda m: draw(label(WHOLE[m[0]], next(count)), WHOLE[m[0]])
                    if m[0] in WHOLE else '\ufffd', text)
