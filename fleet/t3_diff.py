"""Read-only turn review. File list with line-numbered unified hunks."""
import re
from dataclasses import dataclass, field

from t3_view import (BLUE, BOLD, DIM, FAINT, GREEN, MAUVE, RED, RESET, RULE,
                     TEXT, USER_BG, aside, chop, clean, clip, fit, tabs, width, wrap)


@dataclass
class File:
    path: str
    body: list = field(default_factory=list)
    hunks: list = field(default_factory=list)
    added: int = 0
    deleted: int = 0

    def counts(self):
        return f'{GREEN}+{self.added}{RESET} {RED}-{self.deleted}{RESET}'


def files(repos):
    result = []
    for repo, patch in repos:
        prefix = clean(repo).rstrip('/') + '/' if repo else ''
        current = None
        old = new = 0
        for line in clean(patch, raw=True).splitlines():
            if line.startswith('diff --git ') or current is None:
                path = line.rsplit(' b/', 1)[-1] if line.startswith('diff --git ') else 'Changes'
                current = File(prefix + path)
                result.append(current)
                if line.startswith('diff --git '):
                    continue
            if not current.hunks and line.startswith(('+++ ', '--- ')):
                path = line[4:].split('\t')[0]
                if path != '/dev/null':
                    current.path = prefix + re.sub('^[ab]/', '', path)
                continue
            match = re.match(r'^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@', line)
            if match:
                old, new = map(int, match.groups())
                current.hunks.append(len(current.body))
                current.body.append((MAUVE, '', line))
            elif current.hunks and line.startswith('+'):
                current.added += 1
                current.body.append((GREEN, str(new), line))
                new += 1
            elif current.hunks and line.startswith('-'):
                current.deleted += 1
                current.body.append((RED, str(old), line))
                old += 1
            elif current.hunks and line.startswith(' '):
                current.body.append((TEXT, str(new), line))
                old, new = old + 1, new + 1
            elif not line.startswith('index '):
                current.body.append((DIM, '', line))
    return result


class Review:
    def __init__(self, title):
        self.title, self.note = title, 'Reading checkpoints…'
        self.files = []
        self.index = self.top = 0
        self.page = 1
        self.rows, self.marks = [], []
        self.layout = None

    def load(self, result):
        if isinstance(result, Exception):
            self.note = ' '.join(clean(result).split())
        else:
            self.files = files(result)
            self.note = 'No file changes in these checkpoints'

    def key(self, kind, key):
        if not self.files:
            return
        if key in ('left', 'right', 'tab', 's-tab'):
            delta = 1 if key in ('right', 'tab') else -1
            self.index, self.top = (self.index + delta) % len(self.files), 0
        elif key in ('n', 'p'):
            if key == 'n':
                self.top = next((i for i in self.marks if i > self.top), self.top)
            else:
                self.top = next((i for i in reversed(self.marks) if i < self.top), 0)
        elif key in ('home', 'end'):
            self.top = 0 if key == 'home' else max(0, len(self.rows) - self.page)
        else:
            delta = 3 * key if kind == 'wheel' else {
                'up': -1, 'k': -1, 'down': 1, 'j': 1,
                'pgup': -self.page, 'pgdn': self.page}.get(key, 0)
            self.top = max(0, min(self.top + delta, len(self.rows) - 1))

    def render(self, h, w):
        self.page = max(1, h - 4)
        self.side = min(36, w // 3) if w >= 88 else 0
        head = f' {BLUE}{BOLD}Changes{RESET}  {TEXT}{self.title}{RESET}'
        hints = '← → files   n p hunks   ↑ ↓ scroll   esc back'
        if not self.files:
            return [head, '', *wrap(' ' + self.note, w), '', ' esc back']
        file = self.files[self.index]
        count = f'{self.index + 1}/{len(self.files)}'
        main = w - self.side
        if self.layout != (self.index, w):
            self.rows, self.marks, self.layout = [], [], (self.index, w)
            for i, (tone, no, line) in enumerate(file.body):
                if tone == MAUVE:
                    self.marks.append(len(self.rows))
                parts = chop(tabs(line), max(8, main - 9))
                for j, part in enumerate(parts):
                    num = no if not j else ''
                    gutter = aside(f'{FAINT}{num:>5} {RULE}│{RESET} ')
                    self.rows.append(f'{gutter}{tone}{part}{RESET}')
            self.top = min(self.top, max(0, len(self.rows) - self.page))
        result = [head, RULE + '─' * w + RESET,
                  f' {DIM}{count}  {TEXT}{BOLD}{fit(file.path, w - 22)}{RESET}  {file.counts()}']
        start = min(max(0, self.index - self.page // 2), max(0, len(self.files) - self.page))
        for i in range(self.page):
            row = self.rows[self.top + i] if self.top + i < len(self.rows) else ''
            prefix = ''
            if self.side:
                if start + i < len(self.files):
                    obj = self.files[start + i]
                    style = USER_BG + TEXT if obj is file else DIM
                    path = fit(obj.path, self.side - width(obj.counts()) - 5)
                    prefix = f'{style} {path}  {obj.counts()}'
                prefix += ' ' * max(0, self.side - width(prefix) - 1) + RESET + RULE + '│' + RESET
            result.append(prefix + clip(row, main))
        return result + [f' {DIM}{hints}{RESET}']
