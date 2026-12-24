"""Up in the box of a new thread: what was sent before from the same folder, by T3's threads there
and by native Claude Code. A part of t3_ui.App.

Only what can be sent again whole. Claude Code's file has words in place of pastes and pictures,
so a prompt with a paste that is gone, or with a picture, is left out."""
import json
import re
import time
from pathlib import Path

import t3_talk as talk
from t3_bang import is_shell, words_of
from t3_client import T3Error
from t3_images import MARK
from t3_setup import SURE
from t3_view import CONTROL, Thread, epoch, from_agent

THREADS, PATIENCE = 20, 5  # the newest of the folder, and s for all of them
PLACE = re.compile(r'\[(Pasted text|\.\.\.Truncated text|Image) #(\d+)[^\]\n]*\]')


def whole(entry, home):
    """A line of history.jsonl with its pastes in it, or None"""
    pastes, gone = entry.get('pastedContents') or {}, False

    def paste(m):
        nonlocal gone
        found = pastes.get(m[2]) or {}
        text, name = found.get('content'), str(found.get('contentHash') or '')
        if text is None and re.fullmatch('[0-9a-f]+', name):
            try:
                text = (home/'paste-cache'/f'{name}.txt').read_text('utf-8')
            except (OSError, ValueError):
                pass
        gone = gone or m[1] == 'Image' or not isinstance(text, str)
        return '' if gone else text
    text = PLACE.sub(paste, entry['display'])
    return None if gone else text


def native(home, folder):
    """[(when, text, no pictures)] that Claude Code keeps for a folder"""
    out, mark = [], json.dumps(folder, ensure_ascii=False)
    try:
        with open(home/'history.jsonl', encoding='utf-8', errors='replace') as f:
            for line in f:
                if mark not in line:  # megabytes, and few are of this folder
                    continue
                try:
                    entry = json.loads(line)
                    text = entry['project'] == folder and whole(entry, home)
                    if text and not is_shell(text) and not talk.FROM.match(text):
                        out.append((entry['timestamp'] / 1000, text, ()))
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
    except OSError:
        pass
    return out


def in_threads(client, tids):
    """The same of T3's threads"""
    out, end = [], time.monotonic() + PATIENCE
    for tid in tids:
        left = end - time.monotonic()
        if left <= 0:
            break
        t = Thread(tid)
        try:
            t.apply(client.projection(tid))
        except (T3Error, LookupError, TypeError, AttributeError):
            continue
        out += [(epoch(i.get('startedAt') or i.get('completedAt') or i.get('updatedAt')),
                 words_of(i['text']), i.get('attachments') or ())
                for i in t.items() if i['type'] == 'user_message' and i.get('text')
                and i.get('creationSource') != 'provider' and not from_agent(i)]
    return out


def in_order(rows):
    """[(text, its pictures)], oldest first, one said twice where it was said last"""
    found = {}
    for _, text, pictures in sorted(rows, key=lambda r: r[0]):
        text = CONTROL.sub('', MARK.sub('\ufffd', text))
        if text.strip():
            found.pop(text.strip(), None)
            found[text.strip()] = text, pictures
    return list(found.values())


class Before:
    """In the panel: `recall`, the row that is up; `recalled`, its text, `before`, the draft it
    hid, `laid`, those hid earlier; `prompts`, (place, rows), and `looking`, since when"""

    def from_folder(self):
        p = self.panel
        return p.get('recall') is not None and p['text'].text == p['recalled']

    def own_words(self):
        """What was typed here and not sent. An earlier prompt that is only looked at is not"""
        p = self.panel
        rows = [*p.get('laid', ()), p.get('before', ''),
                '' if self.from_folder() else self.typed()]
        return '\n'.join(r for r in rows if r.strip())

    def hidden(self, sent):
        p = self.panel
        return '\n'.join(r for r in (*p.get('laid', ()), p.get('before', ''))
                         if r.strip() and r != sent)

    def still_looking(self):
        """An enter just after up is meant for what up brings"""
        p = self.panel
        since, text = p.get('looking') or (0, None)
        if text != p['text'].text:
            return False
        if time.monotonic() - since > PATIENCE + 1:
            p['looking'] = None
            self.say('The earlier prompts did not come · enter again starts with what is here')
        else:
            self.say('Still looking for the earlier prompts of this folder', 2)
        return True

    def claude_home(self):
        return None if self.demo else Path.home()/'.claude'

    def look_back(self, place):
        p, e = self.panel, self.panel['text']
        folder = place[1] or self.folder(place[0])
        tids = [t['id'] for t in self.shell.rows() if t.get('projectId') == place[0] and
                (t.get('worktreePath') or self.folder(place[0])) == folder][:THREADS]
        home, looking = self.claude_home(), (time.monotonic(), e.text)
        p['looking'] = looking

        def run():
            return in_order((native(home, folder) if home else []) +
                            in_threads(self.client, tids))

        def done(rows):
            if p.get('looking') is not looking:
                return
            p['looking'] = None
            p['prompts'] = place, [] if isinstance(rows, Exception) else rows
            # Never under what he has typed or chosen since
            if self.panel is p and not p['field'] and e.text == looking[1] and \
                    self.place_of(p['values']) == place:
                if self.from_folder():  # one of another folder: from the newest here
                    p['recall'] = len(p['prompts'][1]) + len(p.get('laid', ()))
                self.older(-1)
                if e.text != looking[1]:
                    # An enter on its way was for what was there
                    self.brought = time.monotonic() + SURE
        self.apart(run, done)

    def older(self, step):
        """Up and down in the box, as vertical() in the box of a thread"""
        p, e = self.panel, self.panel['text']
        recalled = self.from_folder()
        if recalled:
            self.brought = 0  # he has seen the one before
        else:
            if p.get('recall') is not None:
                p['laid'] = [*p.get('laid', ()), *filter(str.strip, [p['before']])]
                p['recall'], p['before'] = None, ''
            if e.vertical(step, self.size[1] - self.inset - 4) or step > 0:
                return
        place = self.place_of(p['values'])
        was, rows = p.get('prompts') or (None, [])
        if was != place:
            if step < 0:
                self.look_back(place)
                return
            rows = []  # another folder since: down is the draft
        rows = rows + [(text, ()) for text in p.get('laid', ())]
        if not recalled:
            if not rows:
                self.say('Nothing was sent from this folder before')
                return
            p['before'], p['recall'] = self.typed(), len(rows)
        p['recall'] = min(max(p['recall'] + step, 0), len(rows))
        if p['recall'] == len(rows):
            if not rows and step < 0:
                self.say('Nothing was sent from this folder before')
            e.set(p['before'])
            p['recall'], p['before'] = None, ''
        else:
            e.set(self.with_images(*rows[p['recall']]))
            p['recalled'] = e.text
