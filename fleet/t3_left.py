"""What was typed in the window of a thread that handed over, and not sent: up brings it back in
the window of its successor. The new one is mostly open by then and has its own draft, so it is
left in a file beside that."""
import json
import time
import uuid


def unsent(record):
    """The texts in a window's record, the box last: up brings the last one first"""
    texts = [m.get('text') for m in record.get('sending') or []]
    texts += [record.get('stash'), record.get('draft')]
    return [x for x in texts if isinstance(x, str) and x.strip()]


def leave_words(t3, old, new):
    """After the old window has closed, for the new one, open or not"""
    from t3_ui import Drafts
    drafts, end = Drafts(t3.client.base, old), time.monotonic() + 5
    try:
        while not drafts.mine and time.monotonic() < end:
            time.sleep(0.1)
            drafts.mine = drafts.locked()
        try:  # though a window is still open: a line twice is better than none
            record = json.loads(drafts.path.read_text())
        except FileNotFoundError:
            record = {}
        # Left to it in its turn, and no window of it has opened since
        before = drafts.path.with_suffix('.left')
        try:
            older = json.loads(before.read_text())
        except (OSError, ValueError):
            older = []
        have = t3.thread(old)
        record['sending'] = [m for m in record.get('sending') or []
                             if not have.has_message(m.get('mid'))]
        texts = older + unsent(record)
        if texts:
            to = Drafts(t3.client.base, new)
            path = to.path.with_suffix('.left')
            to.close()
            part = path.with_suffix(f'.{uuid.uuid4().hex}')
            part.touch(0o600)
            part.write_text(json.dumps(texts))
            part.replace(path)
            before.unlink(missing_ok=True)
        # Taken along: the old thread out of the archive would offer it a second time
        if record and texts and drafts.mine:
            drafts.save(dict(record, sending=[], stash='', draft='', at=0))
    finally:
        drafts.close()


class Inherits:
    """A part of t3_ui.App"""

    def take_left(self):
        t = self.thread
        if not t or not t.loaded or not self.drafts.mine or self.starting or self.posting:
            return
        path = self.drafts.path.with_suffix('.left')
        try:
            texts = json.loads(path.read_text())
        except (OSError, ValueError):
            return
        for text in texts:
            self.clear(text)
        self.save()  # on disk here before it goes there
        path.unlink(missing_ok=True)
        self.dirty = True
        self.say('up brings back what was not sent in the thread this one took over from', 30)
