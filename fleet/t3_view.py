"""What a T3 thread looks like: its state from the server's events, and that as lines.
No terminal and no network here."""
import json
import re
import time
import unicodedata
from datetime import datetime

import t3_talk as talk
from t3_paste import labels

ACTIVE = ('preparing', 'starting', 'running', 'waiting')
DONE = ('completed', 'interrupted', 'failed', 'cancelled', 'rolled_back')
COLLECTIONS = {'checkpoint': 'checkpoints', 'run': 'runs', 'turn-item': 'turnItems', 'runtime-request': 'runtimeRequests',
               'message': 'messages', 'provider-thread': 'providerThreads',
               'provider-session': 'providerSessions'}

RESET = '\x1b[0m'
BOLD = '\x1b[1m'
ITALIC = '\x1b[3m'


def rgb(value, ground=38):
    return f'\x1b[{ground};2;{value >> 16};{value >> 8 & 255};{value & 255}m'


# Catppuccin Mocha, the greys as .claude/rules/screen.md has them
RULE, FAINT, DIM, TEXT = rgb(0x585b70), rgb(0x7f849c), rgb(0x9399b2), rgb(0xcdd6f4)
GREEN, RED, YELLOW, BLUE, MAUVE, PEACH, TEAL = map(
    rgb, (0xa6e3a1, 0xf38ba8, 0xf9e2af, 0x89b4fa, 0xcba6f7, 0xfab387, 0x94e2d5))
USER_BG = rgb(0x313244, 48)
# Marks for t3_select, which no terminal sees. Copying gives the source and not the screen, so
# what drawing changes is said here: not text but decoration, a whole row of it, a row that
# carries on the one above after what stood between them, and the source of the next cell
ASIDE, ENDASIDE, SKIP = '\x1b[9003m', '\x1b[9004m', '\x1b[9007m'
JOIN, SOURCE = '\x1b[9005;%dm', '\x1b[9006;%dm'
# In a row of a table: 3k+1 is what stands before column k, 3k+2 its text, 3k+3 what closes
# the last one. The rows of a wrapped cell are read before the next column. A JOIN after one
# of these joins its column, not the row
COLUMN = '\x1b[9009;%dm'
# A click up to the UNLINK copies this kept text
CLICK, UNLINK = '\x1b[9008;%dm', '\x1b[9002m'
OPEN = '\x1b[9000;%dm'  # a click opens the thread with that id
# Round a web address in the rows on the screen, some of which are drawn again. Of no width, and
# write() makes the terminal's own link of it
WEB, ENDWEB = '\x1b[9010;%dm', '\x1b[9011m'
KEPT, NUMBERS, KEEP = {}, {}, 32_000_000
CONTROL = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]')
ANSI = re.compile(r'\x1b\[[0-9;]*m')


TABBED = r'\x1b\[9006;\d+m[^\x1b](?:\x1b\[9006;0m[^\x1b])*'
WORDS = re.compile(TABBED + r'|\x1b\[[0-9;]*m| +|[^ \x1b]+')
CELLS = re.compile(TABBED + r'|\x1b\[[0-9;]*m|[^\x1b]')


def keep(text):
    """A number for a text. The oldest go when there is too much, never the first two"""
    if text not in NUMBERS:
        number = NUMBERS[text] = max(KEPT, default=-1) + 1 if len(KEPT) < 3 else \
            next(reversed(KEPT)) + 1
        KEPT[number] = text
        keep.size += len(text)
        while keep.size > KEEP and len(KEPT) > 3:
            old = next(n for n in KEPT if n > 1)
            keep.size -= len(KEPT[old])
            del NUMBERS[KEPT.pop(old)]
    return NUMBERS[text]


keep.size = 0
keep('')
keep('\t')


def source(text):
    """Drawn text back to what it was drawn from"""
    return ANSI.sub('', re.sub(r'\x1b\[9006;(\d+)m([^\x1b])',
                               lambda m: KEPT.get(int(m[1]), m[2]), text))


def tabs(text):
    """Tabs as blanks, which copy as the tabs they were"""
    if '\t' not in text:
        return text
    lines = []
    for line in text.split('\n'):
        out, used = '', 0
        for i, part in enumerate(line.split('\t')):
            if i:
                n = 4 - used % 4
                out += SOURCE % 1 + ' ' + (SOURCE % 0 + ' ') * (n - 1)
                used += n
            out += part
            used += width(part)
        lines.append(out)
    return '\n'.join(lines)


def flow(text):
    """All on one line, and copied with the line breaks it has"""
    return re.sub(r'\s+', lambda m: ' ' if m[0] == ' ' else SOURCE % keep(m[0]) + ' ',
                  text.strip())


def trim(text, limit):
    """fit(), but its ellipsis copies as all that it hides"""
    if width(text) <= limit:
        return text
    used = 0
    for m in CELLS.finditer(text):
        used += width(m[0])
        if used > limit - 1:
            break
    return text[:m.start()] + SOURCE % keep(source(text[m.start():])) + '…' if limit > 0 else ''


def chop(text, limit):
    """Rows cut by width and not by words, for code"""
    if width(text) <= limit:
        return [text]
    rows, row, used = [], '', 0
    for token in CELLS.findall(text):
        n = width(token)
        if used and used + n > limit:
            rows.append(row)
            row, used = JOIN % 0, 0
        row, used = row + token, used + n
    return rows + [row]


def clean(text, raw=False):
    """Text from a model or a tool: no escape sequence reaches the terminal"""
    text = str(text if text is not None else '').replace('\r\n', '\n')
    text = text if raw else text.expandtabs(4)
    return CONTROL.sub('', re.sub(r'\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)?|.)', '',
                                  text))


def cell(ch):
    if ch < '\u0300':
        return 1
    if unicodedata.combining(ch) or ch in '\u200b\u200c\u200d\u2060\ufeff' or \
            '\ufe00' <= ch <= '\ufe0f':
        return 0
    return 2 if unicodedata.east_asian_width(ch) in 'WF' else 1


def width(text):
    text = ANSI.sub('', text)
    return len(text) if text.isascii() else sum(map(cell, text))


def aside(text):
    return ASIDE + text + ENDASIDE


def fit(text, limit):
    """Cut plain text to a width, with an ellipsis"""
    if width(text) <= limit:
        return text
    out, used = [], 0
    for ch in text:
        used += cell(ch)
        if used > limit - 1:
            break
        out.append(ch)
    return ''.join(out) + '…' if limit > 0 else ''


def clip(line, limit):
    """A drawn row cut to the screen, its colours kept"""
    if width(line) <= limit:
        return line
    out, used = [], 0
    for token in re.findall(r'\x1b\[[0-9;]*m|[^\x1b]', line):
        if token[0] != '\x1b':
            used += cell(token)
            if used > limit:
                break
        out.append(token)
    return ''.join(out) + RESET + UNLINK * ('\x1b[900' in line) + ENDWEB * ('\x1b[9010' in line)


def wrap(text, limit):
    """Lines of a text that may hold SGR codes, each closed and reopened"""
    if '\n' in text:
        return [row for part in text.split('\n') for row in wrap(part, limit)]
    limit = max(limit, 4)
    lines, line, used, style, gap = [], '', 0, '', ''
    for token in WORDS.findall(text):
        if token[-1] == 'm' and token[0] == '\x1b' and ANSI.fullmatch(token):
            line += token
            style = '' if token == RESET else style + token
            continue
        w = width(token)
        if token[0] == ' ' or token[0] == '\x1b' and token[-1] == ' ':
            if used + w <= limit:
                line, used = line + token, used + w
            else:
                used, gap = limit, gap + source(token)
            continue
        if used and used + w > limit:
            lines.append(line + (RESET if style else ''))
            line, used, gap = JOIN % keep(gap) + style, 0, ''
        if w > limit and token[0] == '\x1b':
            # A short form keeps all it stands for in its first cell
            token = ''.join(re.findall(r'\x1b\[9006;\d+m[^\x1b]', token)[:limit])
            w = width(token)
        while w > limit:
            take, n = 0, 0
            while take < len(token) and n + cell(token[take]) <= limit:
                n += cell(token[take])
                take += 1
            take = max(take, 1)
            lines.append(line + token[:take] + (RESET if style else ''))
            token, line = token[take:], JOIN % 0 + style
            w = width(token)
        line, used = line + token, used + w
    lines.append(line + (RESET if style else ''))
    return lines


def cut(text, limit):
    """Rows to be selected and copied: nothing dropped, and none ends in a blank, which a
    selection would lose"""
    rows, text, join = [], ' '.join(text.splitlines()).strip(), ''
    while width(text) > limit:
        take = used = 0
        while used + cell(text[take]) <= limit:
            used += cell(text[take])
            take += 1
        while take > 1 and text[take - 1] == ' ':
            take -= 1
        take = max(take, 1)
        rows.append(join + text[:take])
        text, join = text[take:], JOIN % 0
    return rows + [join + text]


PATH = r'(?:~|(?<![\w/.:~-]))/[^\s`\'"()\[\]<>|;,]*[^\s`\'"()\[\]<>|;,.:]'
# Bold and italic can hold any of these, and nothing in them is itself bold or italic
MARKED = re.compile(
    r'(?<!`)(?P<ticks>`+)(?!`)(?P<code>[^\n]+?)(?<!`)(?P=ticks)(?!`)'
    r'|!?\[(?P<label>(?:`[^`\n]+`|[^][\n`])+)\]'
    r'\((?P<to>(?:[^()\s]|\([^()\s]*\))+)(?:\s+"[^"\n]*")?\)'
    r'|<(?P<auto>https?://[^\s<>]+)>|(?P<url>https?://[^\s<>*`"]+)'
    r'|\\(?P<mark>[*_`\[\]#~<>|])')
# What stands for bold, italic and one of the above until it is drawn: no text has these
STRONG, SLANT, APART = '\ufdd1', '\ufdd2', '\ufdd3'
SET_APART = re.compile(f'({STRONG}|{SLANT}|{APART}\\d+{APART})')
EMPHASIS = [(re.compile(a), b) for a, b in (
    (r'(?<![\w*])\*\*\*(?=[^\s*])([^*\n]+?)(?<=\S)\*\*\*(?![\w*])',
     rf'{STRONG}{SLANT}\1{SLANT}{STRONG}'),
    # Neither src/**/a.py nor tests/*.py nor __init__ is meant as one
    (r'(?<!/)\*\*(?=\S)(.+?)(?<=\S)\*\*', rf'{STRONG}\1{STRONG}'),
    (r'(?<![\w/.-])__(?=(?:[^\s_]|_(?!_))+\s)((?:[^_\n]|_(?!_))+)(?<=\S)__(?![\w/-])',
     rf'{STRONG}\1{STRONG}'),
    (r'(?<![\w*/])\*(?=[^\s*.])([^*\n]+?)(?<=[^\s/])\*(?![\w*]|\.\w)', rf'{SLANT}\1{SLANT}'),
    (r'(?<![\w/.-])_(?=[^\s_])([^_\n]+?)(?<=\S)_(?![\w/-]|\.\w)', rf'{SLANT}\1{SLANT}'))]


def address(url):
    """(it, what follows it): a full stop or a bracket after an address ends the sentence"""
    end = len(url)
    while end and (url[end - 1] in '.,;:!?\'…' or url[end - 1] in ')]}' and
                   url.count(url[end - 1], 0, end) > url.count('([{'[')]}'.index(url[end - 1])], 0, end)):
        end -= 1
    return url[:end], url[end:]


def clickable(text, whole, colour):
    return f'{CLICK % keep(whole)}{colour}{text}{RESET}{UNLINK}'


def by_name(path):
    """A long path as its last part, which copies as all of it. '' for a short one"""
    if len(path) < 30 or path.count('/') < 3 or not re.fullmatch(PATH, path):
        return ''
    name = path.rstrip('/').rsplit('/', 1)[-1]
    name = name if '.' in name else '…/' + name
    return SOURCE % keep(path) + name[0] + ''.join(SOURCE % 0 + ch for ch in name[1:])


def inline(text, base='', short=False):
    """short: long paths by their file name, also outside links"""
    apart = []

    def path(m):
        name = by_name(m[0])
        return clickable(name, m[0], BLUE) if name else m[0]

    def set_apart(m):
        if m['code']:
            code = m['code']
            if len(m['ticks']) > 1 and code[0] == code[-1] == ' ' and code.strip():
                code = code[1:-1]
            name = short and by_name(code)
            if not name and re.fullmatch(r'https?://[^\s<>]+', code):
                apart.append(clickable(code, code, PEACH))
            else:
                apart.append(clickable(name, code, BLUE) if name else f'{PEACH}{code}{RESET}')
        elif m['label']:
            label = re.sub(r'`([^`]+)`|\*\*(.+?)\*\*', r'\1\2', m['label'])
            apart.append(clickable(by_name(label) or label, m['to'], BLUE))
        elif m['mark']:
            apart.append(m['mark'])
        else:
            url, rest = (m['auto'], '') if m['auto'] else address(m['url'])
            apart.append(f'{CLICK % keep(url)}{url}{UNLINK}{rest}')
        return f'{APART}{len(apart) - 1}{APART}'
    text = MARKED.sub(set_apart, re.sub(f'[{STRONG}{SLANT}{APART}]', '', text))
    for pattern, by in EMPHASIS:
        text = pattern.sub(by, text)
    out, on = [base], []
    for i, part in enumerate(SET_APART.split(text)):
        if part in (STRONG, SLANT):
            style = BOLD if part == STRONG else ITALIC
            if style in on:
                on.remove(style)
                out += [RESET, base, *on]
            else:
                on.append(style)
                out.append(style)
            continue
        if i % 2:
            part = apart[int(part[1:-1])]
        elif short:
            part = re.sub(PATH, path, part)
        # What was coloured in it ends with a reset, which ends these too
        out += [part, base, *on] if RESET in part else [part]
    return ''.join(out) + (RESET if base else '')


DELIMITER = re.compile(r'\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?')
NO_ROW = re.compile(r'\s*(>|```|~~~|#{1,6}\s|[-*+]\s|\d+[.)]\s)')
BARS = re.compile(r'\\.|(\|)')
BARS_BUT_IN_CODE = re.compile(r'\\.|`[^`]+`|(\|)')
QUOTED = re.compile(r'\s*> ?')
LEAST, ROOMY, TALLEST = 4, 30, 4


def cells_of(line, count=0):
    """(what stands around the cells of a table's row, the cells). Together they are the line.
    count: the columns there are. Nothing is dropped from a row with more"""
    for bars in BARS, BARS_BUT_IN_CODE:
        found = [m.start() for m in bars.finditer(line) if m[1]]
        start, end = len(line) - len(line.lstrip()), len(line.rstrip())
        at = found.pop(0) + 1 if found and found[0] == start else start
        close = found.pop() if found and found[-1] == end - 1 else end
        around, cells = [line[:at]], []
        for bar in [*found, close]:
            text = line[at:bar]
            cell = text.strip()
            lead = len(text) - len(text.lstrip()) if cell else len(text)
            around[-1] += text[:lead]
            cells.append(cell)
            around.append(text[lead + len(cell):] + line[bar:bar + 1])
            at = bar + 1
        around[-1] = around[-1] + line[close + 1:]
        if not count or len(cells) <= count:
            break
    while count and len(cells) > count:
        cells[-2:] = [cells[-2] + around.pop(-2) + cells[-1]]
    short = max(count - len(cells), 0)
    return around + [''] * short, cells + [''] * short


def indent(line):
    return width(line[:len(line) - len(line.lstrip())].expandtabs(4))


def shares(ideal, least, room):
    """The width of each column. One that asks for less than its share gets what it asks"""
    out, wide = list(ideal), list(range(len(ideal)))
    if sum(ideal) <= room:
        return out
    while small := [k for k in wide if ideal[k] <= room // len(wide)]:
        room -= sum(ideal[k] for k in small)
        wide = [k for k in wide if k not in small]
    for k in wide:
        out[k] = min(least[k], room // len(wide))
    spare, asked = room - sum(out[k] for k in wide), sum(ideal[k] - out[k] for k in wide)
    for k in wide:
        more = spare * (ideal[k] - out[k]) // max(asked, 1)
        spare, asked = spare - more, asked - (ideal[k] - out[k])
        out[k] += more
    return out


def cell_rows(text, limit):
    """wrap(), but a blank at the end of a row goes to the join, or it would push the text
    aside where that stands right or centred"""
    rows = wrap(text, limit)
    for i in range(len(rows) - 1):
        blank = re.search(r'( +)((?:\x1b\[[0-9;]*m)*)$', rows[i])
        if blank:
            number = re.match(r'\x1b\[9005;(\d+)m', rows[i + 1])
            rows[i] = rows[i][:blank.start()] + blank[2]
            rows[i + 1] = JOIN % keep(blank[1] + KEPT.get(int(number[1]), '')) + \
                rows[i + 1][number.end():]
    # A link that goes on in the next row ends here in this one, not in the next column
    return [row + UNLINK * ('\x1b[9008' in row) for row in rows]


def table(lines, limit, short=False):
    """As Claude Code draws one: columns, or where they get too narrow to read a line for each
    cell. Copied, both are the table as it was written"""
    head, marks = lines[:2]
    around, titles = cells_of(head)
    n, pad = len(titles), min(indent(head), limit // 4)
    sides = [(m[:1] == ':', m[-1:] == ':') for m in cells_of(marks)[1]]
    rows = [(around, titles)] + [cells_of(line, n) for line in lines[2:]]
    # A bar that is text waits as a character that means nothing to inline()
    drawn = [[inline(cell.replace('\t', ' ').replace('\\|', '\ufdd0'), '' if r else BOLD, short)
              .replace('\ufdd0', SOURCE % keep('\\|') + '|') for cell in cells]
             for r, (_, cells) in enumerate(rows)]
    limit, margin = limit - pad, aside(' ' * pad)
    room = limit - 3 * n - 1
    if room >= LEAST * n:
        ideal = [max(max(width(row[k]) for row in drawn), 1) for k in range(n)]
        least = [max([LEAST, *(width(word) for row in drawn for word in ANSI.sub(
            '', row[k]).split())]) for k in range(n)]
        widths = shares(ideal, least, room)
        wrapped = [[cell_rows(cell, w) for cell, w in zip(row, widths)] for row in drawn]
        if all(len(cell) <= TALLEST or w >= ROOMY for row in wrapped for cell, w in zip(row, widths)):
            return columns(rows, marks, wrapped, widths, sides, margin, short)
    if len(rows) == 1:
        return [row for line in lines for row in wrap(tabs(line), limit + pad)]
    return blocks(rows, marks, drawn, limit, margin)


def columns(rows, marks, wrapped, widths, sides, margin, short):
    def rule(left, cross, right, first=''):
        bar = left + cross.join('─' * (w + 2) for w in widths) + right
        return margin + RULE + (first + bar[0] + aside(bar[1:]) if first else SKIP + bar) + RESET
    out = [rule('┌', '┬', '┐')]
    # In a few lines of what an agent said, rules are for rows that wrap
    ruled = not short or any(len(cell) > 1 for row in wrapped[1:] for cell in row)
    for r, ((around, _), cells) in enumerate(zip(rows, wrapped)):
        if r == 1:
            out.append(rule('├', '┼', '┤', SOURCE % keep(marks)))
        elif r and ruled:
            out.append(rule('├', '┼', '┤'))
        tall = max(map(len, cells))
        for i in range(tall):
            row = JOIN % 0 * bool(i) + margin
            for k, (cell, w, (left, right)) in enumerate(zip(cells, widths, sides)):
                text = cell[i] if i < len(cell) else ''
                gap = w - width(text)
                before = gap // 2 if not r or left and right else gap if right else 0
                bar = aside('│') if i else SOURCE % keep(around[k]) + '│'
                row += f'{COLUMN % (3 * k + 1)}{RULE}{bar}{RESET}{COLUMN % (3 * k + 2)}' \
                    f'{aside(" " * (before + 1))}{text}{aside(" " * (gap - before + 1))}'
            bar = SOURCE % keep(around[-1]) + '│' if i == tall - 1 else aside('│')
            out.append(f'{row}{COLUMN % (3 * len(cells))}{RULE}{bar}{RESET}{COLUMN % 0}')
    if len(rows) == 1:
        out.append(rule('├', '┼', '┤', SOURCE % keep(marks)))
    return out + [rule('└', '┴', '┘')]


def blocks(rows, marks, drawn, limit, margin):
    long, around = min(limit, 40), rows[0][0]
    head = ''.join(a + source(b) for a, b in zip(around, [*drawn[0], ''])) + '\n' + marks
    out = [f'{margin}{RULE}{SOURCE % keep(head)}─{aside("─" * (long - 1))}{RESET}']
    names = [ANSI.sub('', title) for title in drawn[0]]
    for (around, _), cells in zip(rows[1:], drawn[1:]):
        for k, (name, cell) in enumerate(zip(names, cells)):
            name = f'{aside(f"{BOLD}{TEXT}{name}: ")}{RESET}' if name else ''
            for i, row in enumerate(wrap(name + cell, limit - 2)):
                lead = COLUMN % (3 * k + 1) + JOIN % keep(around[k]) if not i else aside('  ')
                # The name is no text of this row, so its column starts after it
                name_end = row.rfind(ENDASIDE + RESET) + len(ENDASIDE + RESET) if name and not i \
                    and ENDASIDE + RESET in row else 0
                out.append(JOIN % 0 * bool(k or i) + margin + lead + row[:name_end] +
                           COLUMN % (3 * k + 2) + row[name_end:] + UNLINK * ('\x1b[9008' in row) +
                           COLUMN % 0)
        out.append(f'{JOIN % 0}{margin}{COLUMN % (3 * len(cells))}{RULE}{SOURCE % keep(around[-1])}─'
                   f'{COLUMN % 0}{aside("─" * (long - 1))}{RESET}')
    return out


def table_end(lines, i):
    """The line after a table that starts at this one, or 0"""
    if i + 1 >= len(lines) or '|' not in lines[i] or '|' not in lines[i + 1] or \
            not DELIMITER.fullmatch(lines[i + 1].strip()) or \
            len(cells_of(lines[i])[1]) != len(cells_of(lines[i + 1])[1]):
        return 0
    end = i + 2
    while end < len(lines) and '|' in lines[end] and not NO_ROW.match(lines[end]):
        end += 1
    return end


def unfinished(line, head):
    """A row of a table that is still being written"""
    (around, cells), (_, titles) = cells_of(line), cells_of(head)
    return len(cells) < len(titles) or head.rstrip()[-1] == '|' and not around[-1].strip()


def markdown(text, limit, previous=None, short=False, writing=False, base=''):
    """writing: more of it comes. A row of a table shows once it is whole, and so does what may
    become the head of one, or every word would move the columns"""
    # Cache only what nothing that follows can change, of the most recent streaming message. A
    # change in width, a rewritten prefix or a different message starts a fresh parse.
    text = clean(text, raw=True).strip('\n')
    out, fence, start = [], None, 0
    if previous and previous['width'] == limit and text.startswith(previous['prefix']):
        start = len(previous['prefix'])
        out, fence = previous['rows'].copy(), previous['fence']
    fence_label = previous.get('label', False) if previous and start else False
    lines = text[start:].split('\n')
    last, end, open_ = len(lines) - 1, 0, previous is not None
    for i, line in enumerate(lines):
        if i < end:
            continue
        end = i + 1
        quote = not fence and limit >= 12 and QUOTED.match(line)
        rows = 0 if fence or quote else table_end(lines, i)
        if quote:
            while end <= last and QUOTED.match(lines[end]):
                end += 1
        end = rows or end
        # The last block can still grow, and a line with a bar can still become a table's head
        if open_ and (i == last or end >= last and (quote or rows or '|' in line and not fence)):
            open_ = False
            previous.update(width=limit, prefix=text[:len(text) - len('\n'.join(lines[i:]))],
                            rows=out.copy(), fence=fence, label=fence_label)
        if quote:
            inner, pad = [QUOTED.sub('', row, count=1) for row in lines[i:end]], \
                min(indent(line), limit // 4)
            out += [aside(f'{" " * pad}{RULE}▎{RESET} ') + row for row in markdown(
                '\n'.join(inner), limit - pad - 2, short=short, base=DIM,
                writing=writing and end > last)]
            continue
        if rows:
            if writing and end > max(last, i + 2) and unfinished(lines[last], line):
                rows -= 1
            out += table(lines[i:rows], limit, short)
            continue
        if writing and not fence and line.lstrip()[:1] == '|' and (
                i == last or i == last - 1 and re.fullmatch(r'[\s|:-]*', lines[last])):
            break
        mark = re.match(r'\s*(```+|~~~+)\s*(\S*)', line)
        if mark and (fence is None or (mark[1].startswith(fence) and
                                      not line.lstrip().lstrip(fence[0]).strip())):
            fence = None if fence else mark[1]
            if not fence and fence_label:
                out.append(SKIP + RULE + '╰' + '─' * min(16, limit - 1) + RESET)
            fence_label = bool(fence and mark[2])
            if fence_label:
                out.append(f'{SKIP}{RULE}╭─ {DIM}{fit(mark[2], limit - 3)}{RESET}')
            continue
        if fence:
            # Code keeps its spaces, so it is cut by width and not by words
            prefix = aside(RULE + '│ ' if fence_label else '  ') + TEAL
            out += [prefix + row + RESET for row in chop(tabs(line), max(limit - 2, 4))]
            continue
        head = re.match(r'(#{1,6})\s+(.*?)(\s#+)?\s*$', line)
        if head:
            out += wrap(inline(tabs(head[2]), BOLD + BLUE, short), limit)
            continue
        if re.fullmatch(r'\s*([-*_])(\s*\1){2,}\s*', line):
            out.append(SKIP + RULE + '─' * limit + RESET)
            continue
        item = re.match(r'(\s*)([-*+]|\d+[.)])\s+(.*)', line)
        if item:
            lead = tabs(item[1]) + (SOURCE % keep(item[2]) + '•' if item[2] in '-*+' else item[2]) + ' '
            out += [(aside(' ' * width(lead)) if n else lead) + row for n, row in enumerate(
                wrap(inline(tabs(item[3]), base, short), limit - width(lead)))]
            continue
        if '|' in line and line.strip().startswith('|'):
            out += wrap(tabs(line), limit)
            continue
        line = tabs(line)
        pad = ' ' * indent(line)
        if len(pad) > limit // 2:
            pad = ''
        out += [(aside(pad) if n else pad) + row for n, row in enumerate(
            wrap(inline(line[len(pad):], base, short), limit - len(pad)))]
    return out


def epoch(text):
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()
    except (AttributeError, ValueError):
        return 0


def when(at):
    then, now = datetime.fromtimestamp(at), datetime.now()
    far = abs((then.date() - now.date()).days)
    return f'{then:%H:%M}' if not far else f'{then:%a %H:%M}' if far < 7 else f'{then:%-d %b %H:%M}'


def fold(name):
    """cc-roster's fold"""
    return re.sub(r'\s+', '-', (name or '').strip().lower())


def spell(seconds):
    s = int(max(seconds, 0))
    return f'{s}s' if s < 60 else f'{s // 60}m{s % 60:02}s' if s < 3600 else \
        f'{s // 3600}h{s % 3600 // 60:02}m'


def age(then):
    s = int(max(time.time() - then, 0)) if then else 0
    return '' if not then else 'now' if s < 60 else f'{s // 60}m' if s < 3600 else \
        f'{s // 3600}h' if s < 86400 else f'{s // 86400}d'


class Shell:
    """Every thread T3 lists"""

    def __init__(self):
        self.threads, self.projects, self.loaded = {}, {}, False

    def apply(self, value):
        kind = value.get('kind')
        if kind == 'snapshot':
            s = value['snapshot']
            projects = {p['id']: p for p in s['projects']}
            # A later one with no threads is only the projects T3 has looked up again, not all
            if s['threads'] or not self.loaded:
                self.threads = {t['id']: t for t in s['threads']}
                self.projects = projects
            else:
                self.projects.update(projects)
            self.loaded = True
        elif kind == 'thread.updated':
            if value['location'] == 'active':
                self.threads[value['thread']['id']] = value['thread']
            else:
                self.threads.pop(value['thread']['id'], None)
        elif kind == 'thread.patched' and value['threadId'] in self.threads:
            self.threads[value['threadId']].update(value['patch'])
        elif kind == 'thread.removed' and value['location'] == 'active':
            self.threads.pop(value['threadId'], None)
        elif kind == 'project.updated':
            self.projects[value['project']['id']] = value['project']
        elif kind == 'project.removed':
            self.projects.pop(value['projectId'], None)

    def rows(self, words='', under=None):
        """under: the subagents of that thread instead, theirs too"""
        # a copy in one step: workers ask too, while the window takes in what changed
        rows = [t for t in list(self.threads.values()) if not t.get('deletedAt') and (
                is_subagent(t) and under in self.above(t['id']) if under else not is_subagent(t))]
        askers = self.askers() if words else ()
        for word in words.lower().split():
            word = word.removeprefix('@')
            rows = [t for t in rows if word in ' '.join((
                t['title'], fold(t['title']), self.project(t), t['id'], 't3:' + t['id'][-6:],
                (t.get('modelSelection') or {}).get('model') or '',
                'archived' if t.get('archivedAt') else self.state(t, askers))).lower()]
        return sorted(rows, key=lambda t: t.get('updatedAt') or '', reverse=True)

    def above(self, tid):
        """The threads a subagent works for, its own parent first"""
        out = []
        while is_subagent(t := self.threads.get(tid) or {}):
            tid = t['lineage'].get('parentThreadId')
            if not tid or tid in out:
                break
            out.append(tid)
        return out

    def top(self, tid):
        return [tid, *self.above(tid)][-1]

    def askers(self):
        """The threads with a subagent under them that waits for the user"""
        return {up for t in list(self.threads.values()) if awaits(t) for up in self.above(t['id'])}

    def state(self, t, askers=None):
        return 'asking' if t['id'] in (self.askers() if askers is None else askers) else \
            shell_state(t)

    def project(self, thread):
        return self.projects.get(thread['projectId'], {}).get('title', '')

    def find(self, want):
        """Exact id first. A title and a suffix must not identify different threads.
        `t3:` and `@` are how the screen shows a tail and a name"""
        if want in self.threads:
            return self.threads[want]
        bare = re.sub(r'^(t3:|@)', '', want)
        if bare in self.threads:
            return self.threads[bare]
        hits = [t for t in self.rows() if fold(clean(t['title'])) in (fold(want), fold(bare))
                or (len(bare) >= 6 and t['id'].endswith(bare))]
        if len(hits) == 1:
            return hits[0]
        raise ValueError(f'no T3 thread "{want}"' if not hits else
                         f'"{want}" names {len(hits)} threads, use an id: '
                         + ' '.join(t['id'] for t in hits))


def shell_state(thread):
    if thread.get('pendingRuntimeRequest'):
        return 'asking'
    status = thread.get('activityRunStatus') or thread.get('status') or 'idle'
    return {'failed': 'errored', 'waiting': 'working', 'running': 'working', 'queued': 'working',
            'preparing': 'working', 'starting': 'working'}.get(status, 'idle')


def is_subagent(t):
    return (t.get('lineage') or {}).get('relationshipToParent') == 'subagent'


def busy(t):
    state = shell_state(t)
    # A subagent whose session died still has its question
    return state == 'working' or state == 'asking' and (
        not is_subagent(t) or awaits(t) or bool(t.get('activityRunStatus')))


def awaits(t):
    """Whether a subagent waits for the user, by T3's own rule: its parent answers its questions,
    not its permissions, and what a dead session asked is asked no more"""
    asks = is_subagent(t) and not t.get('deletedAt') and t.get('pendingRuntimeRequest')
    if not asks or t.get('creationSource') == 'provider' or asks['kind'] == 'auth_refresh':
        return False
    return bool(asks.get('userOnly') if asks['kind'] == 'user_input' else t.get('activityRunStatus'))


class Thread:
    """One thread: a snapshot, then whole entities replacing one another by id"""

    def __init__(self, tid):
        self.id = tid
        self.thread = {'title': ''}
        self.inherited = []
        self.repositories = set()  # scopes of checkpoints that are not the thread's own
        self.loaded, self.ended = False, None
        self.sequence = -1
        self.timeline = None
        for name in COLLECTIONS.values():
            setattr(self, name, {})

    def apply(self, value):
        kind = value.get('kind')
        if kind == 'snapshot':
            p = value['projection']
            self.timeline = None
            self.thread, self.sequence = p['thread'], value['snapshotSequence']
            for name in COLLECTIONS.values():
                setattr(self, name, {x['id']: x for x in p.get(name, [])})
            # A fork shows its source's history without owning the items
            self.inherited = [v['item'] for v in p.get('visibleTurnItems', [])
                              if v.get('sourceThreadId') != self.id]
            self.repositories = {s['id'] for s in p.get('checkpointScopes') or []
                                 if s.get('repositoryPath')}
            self.loaded, self.ended = True, None
        elif kind == 'event':
            if value['sequence'] <= self.sequence:
                return
            self.sequence = value['sequence']
            event = value['event']
            payload = event.get('payload') or {}
            kind = event['type'].split('.')[0]
            if kind in COLLECTIONS and 'id' in payload:
                if kind == 'run':
                    self.timeline = None
                elif kind == 'turn-item' and self.timeline is not None:
                    # Only replace the tail in place when it cannot move.
                    old = self.timeline[-1] if self.timeline else {}
                    if (old is self.turnItems.get(payload['id']) and
                            old.get('ordinal') == payload.get('ordinal') and
                            old.get('runId') == payload.get('runId') and
                            payload['type'] != 'user_message'):
                        self.timeline[-1] = payload
                    else:
                        self.timeline = None
                getattr(self, COLLECTIONS[kind])[payload['id']] = payload
            elif event['type'] == 'provider-session.detached':
                self.providerSessions.pop(payload['providerSessionId'], None)
            elif kind == 'thread':
                if event['type'] == 'thread.deleted':
                    self.ended = 'this thread was deleted'
                elif payload.get('id', self.id) == self.id:
                    self.thread = {**self.thread, **payload}
        elif kind == 'ended':
            self.ended = value.get('error') or 'T3 ended this thread'

    def ordered(self):
        return sorted(self.runs.values(), key=lambda r: r['ordinal'])

    def active(self):
        runs = [r for r in self.ordered() if r['status'] in ACTIVE]
        return runs[-1] if runs else None

    def compacting(self):
        """Given to a compaction, a message would end it"""
        said = self.messages.get((self.active() or {}).get('userMessageId')) or {}
        return (said.get('text') or '').startswith('/compact')

    def left_over(self):
        """What Claude goes on with by itself after a stop is a turn too, till T3 ends it a few
        seconds later. What such a turn is given ends up behind all others in T3's queue. True
        before that turn shows as well"""
        run = self.active() or {}
        said = self.messages.get(run.get('userMessageId')) or {}
        if run and said.get('creationSource') != 'provider':
            return False
        before = [r for r in self.runs.values() if r['id'] != run.get('id') and
                  r['status'] not in ('queued', 'cancelled', 'rolled_back')]
        last = max(before, key=lambda r: r['ordinal'], default={})
        return last.get('status') == 'interrupted' and \
            time.time() - epoch(last.get('completedAt')) < 10

    def queued(self):
        runs = [r for r in self.runs.values() if r['status'] == 'queued']
        return sorted(runs, key=lambda r: r.get('queuePosition') or 0)

    def pending(self):
        """Open questions and approvals, oldest first, with the item that words each"""
        asks = [r for r in self.runtimeRequests.values() if r['status'] == 'pending']
        if not asks:
            return []
        items = {i['requestId']: i for i in self.turnItems.values() if i.get('requestId')}
        return [(r, items.get(r['id'], {})) for r in sorted(asks, key=lambda r: r['createdAt'])]

    def provider(self):
        """The newest started run's. No event updates activeProviderThreadId, so it only counts
        while no run says. One cancelled in the queue names a provider it never reached"""
        started = [r for r in self.runs.values() if r.get('providerThreadId') and
                   r['status'] not in ('queued', 'rolled_back') and
                   (r.get('startedAt') or r['status'] in ACTIVE)]
        newest = max(started, key=lambda r: r['ordinal'], default={})
        key = newest.get('providerThreadId') or self.thread.get('activeProviderThreadId')
        return self.providerThreads.get(key) or {}

    def sid(self):
        return (self.provider().get('nativeThreadRef') or {}).get('nativeId')

    def driver(self):
        return self.provider().get('driver') or next(
            (i['nativeItemRef']['driver'] for i in reversed(self.inherited)
             if i.get('nativeItemRef')), 'claudeAgent')

    def ran(self):
        """When the last turn it still knows ended. T3 gives those it went back over the time of
        that, and a fork without a turn of its own is as old as what it has from its source"""
        return self.ended_last(self.runs.values()) or max(
            # Not T3's own note on the fork, which is of no turn
            [epoch(i.get('completedAt') or i.get('updatedAt')) for i in self.inherited
             if i.get('runId')], default=0)

    @staticmethod
    def ended_last(runs):
        return max([epoch(r['completedAt']) for r in runs if r.get('completedAt') and
                    r['status'] != 'rolled_back'], default=0)

    def had(self, instance):
        """(the session this thread has on that account, when its last turn there ended)"""
        there = [r for r in self.runs.values() if r.get('startedAt') and instance ==
                 (self.providerThreads.get(r.get('providerThreadId')) or {}).get('providerInstanceId')]
        newest = max(there, key=lambda r: r['ordinal'], default={})
        return self.providerThreads.get(newest.get('providerThreadId')) or {}, \
            self.ended_last(there)

    def next_session(self):
        """(sid, driver, when its last turn ended) of what the next turn resumes. After a move
        back to an account that is the session it had there, with all of its old context. For an
        account it was never on it is the present one: T3 resumes that if both have one home,
        and a thread does not say whether they do"""
        chosen, now = (self.thread.get('modelSelection') or {}).get('instanceId'), self.provider()
        there, ran = self.had(chosen) if chosen != now.get('providerInstanceId') else ({}, 0)
        if not there:
            return self.sid(), self.driver(), self.ran()
        return (there.get('nativeThreadRef') or {}).get('nativeId'), there.get('driver'), ran

    def lacks(self):
        """Whether a move to another account waits for its first turn, and the session it had there
        is not in here. T3's projection leaves out old runs and with them their sessions"""
        chosen, now = (self.thread.get('modelSelection') or {}).get('instanceId'), self.provider()
        return bool(now and chosen) and chosen != now.get('providerInstanceId') and \
            not self.had(chosen)[0]

    def last_status(self):
        active = self.active()
        runs = [r for r in self.ordered() if r['status'] != 'rolled_back']
        return active['status'] if active else runs[-1]['status'] if runs else 'idle'

    def state(self):
        if self.pending():
            return 'asking'
        if self.active():
            return 'working'
        if self.in_background():
            return 'parked'
        return 'errored' if self.last_status() == 'failed' else 'idle'

    def in_background(self):
        """Whether anything goes on after its turn. T3 leaves a native subagent out of the
        provider's tasks until it is about to end"""
        if self.provider().get('pendingBackgroundTasks'):
            return True
        # Archived, a thread lets go of its session, and one of Codex's stays running for good.
        # A subagent's own thread never has a session, nor a run
        return bool(self.providerSessions or not self.runs) and any(
            i['type'] == 'subagent' and i.get('origin') == 'provider_native' and
            i.get('status') in ACTIVE and
            (self.runs.get(i.get('runId')) or {}).get('status') != 'rolled_back'
            for i in self.turnItems.values())

    def native_subagent(self, key):
        """The item of the one its provider knows by that id"""
        return key and next((i for i in self.turnItems.values() if i['type'] == 'subagent' and
                             (i.get('nativeItemRef') or {}).get('nativeId') == key), None)

    def may_have_written(self, ordinal):
        """Did this turn edit a file or run a command, T3's own preparation aside?"""
        runs = {r['id'] for r in self.runs.values() if r['ordinal'] == ordinal}
        return any(i.get('runId') in runs and
                   i['type'] in ('file_change', 'command_execution') and
                   i.get('title') != 'Workspace ready' for i in self.turnItems.values())

    def has_message(self, mid):
        return mid in self.messages

    def items(self):
        if self.timeline is not None:
            return self.timeline
        gone = {r['id'] for r in self.runs.values() if r['status'] == 'rolled_back'}
        waiting = {r['id'] for r in self.queued()}
        own = [i for i in self.turnItems.values()
               if i.get('runId') not in gone and i.get('runId') not in waiting]
        self.timeline = self.inherited + [
            dict(i, missed=self.missed(i)) if i['type'] == 'user_message' else i
            for i in sorted(own, key=lambda i: i['ordinal'])
            # Its advice to send it again would double it, see t3_link.unread
            if i.get('title') != 'Steer delivery not confirmed']
        return self.timeline

    def missed(self, item):
        """What did not happen to a message as its turn was stopped first"""
        run = self.runs.get(item.get('runId')) or {}
        if run.get('status') != 'interrupted':
            return ''
        if 'steer' in (item.get('inputIntent') or ''):
            return 'Not answered' if item.get('status') == 'cancelled' else ''
        return 'Not read' if not run.get('startedAt') and \
            run.get('userMessageId') == item.get('messageId') else ''


def clock(item):
    a, b = epoch(item.get('startedAt')), epoch(item.get('completedAt'))
    return f' {spell(b - a)}' if a and b and b - a >= 2 else ''


def body(text, limit, expanded, colour=DIM, keep=3, tail=False):
    """A tool's output under it, cut unless asked for in full"""
    lines = clean(text, raw=True).rstrip('\n').split('\n') if text else []
    hidden = 0
    if not expanded and len(lines) > keep:
        hidden = len(lines) - keep
        lines = lines[-keep:] if tail else lines[:keep]
    out = []
    for line in lines:
        line = tabs(line)
        for row in (wrap(line, limit - 4) if expanded else [trim(line, limit - 4)]):
            out.append(f'{aside(f"  {RULE}│{RESET} ")}{colour}{row}{RESET}')
    if hidden:
        more = f'{"earlier: " if tail else ""}{hidden} more lines, ctrl-o'
        out.append(f'{SKIP}  {RULE}│{RESET} {FAINT}{fit(more, limit - 4)}{RESET}')
    return out


HIDDEN = ('checkpoint', 'run_interrupt_request')
TOOLS = {'command_execution': 'Bash', 'file_search': 'Search', 'web_search': 'Web search',
         'file_change': 'Edit', 'subagent': 'Agent', 'compaction': 'Compacted',
         'handoff': 'Provider handoff', 'fork': 'Fork', 'thread_created': 'Thread created'}


ABOUT = ('description', 'file_path', 'path', 'query', 'pattern', 'url', 'skill')


def mcp(item):
    """(server, tool), or None. Claude has mcp__server__tool and Codex server.tool, and T3's
    own title for either is the tool alone"""
    name = item.get('toolName') or ''
    if name.startswith('mcp__') and name.count('__') > 1:
        return name[5:].split('__', 1)
    key = (item.get('toolSource') or {}).get('key') or ''
    server = key[4:] if key.startswith('mcp:') else ''
    return [server, name[len(server) + 1:]] if server and name.startswith(server + '.') else None


def tool_name(item):
    if of := mcp(item):
        return clean(f"{of[0]} - {of[1].replace('_', ' ')}")
    # T3's title for Read has the path in it, which is said beside the name
    named = item['type'] == 'dynamic_tool' and item.get('toolName')
    return clean(TOOLS.get(item['type']) or named or item.get('title') or item.get('toolName')
                 or item['type'].replace('_', ' '))


def arguments(item):
    """[(name, value as text)] of a tool that takes several"""
    given = item.get('input') or item.get('arguments')
    # What Claude asks is on screen already, to be answered
    if item['type'] in TOOLS or item.get('toolName') == 'AskUserQuestion' or \
            not isinstance(given, dict):
        return []
    if set(given) == {'summary', 'truncated'}:
        # T3's own cut of a large one. ctrl-o fetches it all
        return [('', clean(given['summary'], raw=True))]
    return [(clean(k), clean(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False),
                             raw=True)) for k, v in given.items()]


def tool_words(item):
    kind = item['type']
    if kind == 'command_execution':
        return talk.inside(item.get('input') or '')
    if kind == 'file_change':
        return (f"{item['fileName']} +{item.get('additions', 0)} -{item.get('deletions', 0)}")
    if kind == 'file_search':
        return item.get('pattern')
    if kind == 'web_search':
        return ', '.join(item.get('patterns') or [])
    given = item.get('input') or item.get('arguments')
    return (not isinstance(given, dict) and given) or item.get('message') or \
        item.get('prompt') or ''


def told(name, value):
    return f'{name}: {value}' if name else value


def gist(item, given):
    """A tool's arguments on one line: what it is about where it has one such word, and else
    all of them, the short ones first and each long one cut"""
    about = next((v for k in ABOUT for name, v in given if name == k and v), None)
    if about and not mcp(item):
        return flow(about)
    if len(given) == 1:
        return flow(told(*given[0]))
    return ', '.join(told(k, trim(flow(v), 40)) for k, v in
                     sorted(given, key=lambda a: width(a[1]) > 40))


def tool_output(item):
    out = item.get('output', item.get('result', item.get('summary')))
    if isinstance(out, (dict, list)):
        out = json.dumps(out, ensure_ascii=False, indent=1)
    return out


def bullet(text, limit, lead, colour, previous=None, writing=False):
    rows = markdown(text, limit - 2, previous, writing=writing)
    first, rest = aside(f'{colour}{lead}{RESET} '), aside('  ')
    return [(first if i == 0 else rest) + row for i, row in enumerate(rows)]


def stands_for(words, whole):
    """Words that copy as the whole they stand for"""
    return SOURCE % keep(whole) + words[0] + ''.join(SOURCE % 0 + ch for ch in words[1:])


def user_block(text, limit, colour=BLUE, ink=TEXT):
    rows = wrap(labels(tabs(clean(text, raw=True)), stands_for), limit - 4)
    out = [f'{USER_BG}{colour}{aside("❯ " if i == 0 else "  ")}{ink}{r}'
           f'{aside(" " * (limit - 2 - width(r)))}{RESET}' for i, r in enumerate(rows)]
    return out


def from_agent(message):
    """T3 records whatever comes through this API as the user's, so for the fleet's own
    messages only their first words tell"""
    return message.get('createdBy') not in (None, 'user') or \
        bool(talk.FROM.match(message.get('text') or ''))


def message_out(item):
    """(to whom, the text) when a command does nothing but send another agent a message"""
    given = item.get('input')
    if item['type'] == 'dynamic_tool' and item.get('toolName') == 'SendMessage' and \
            isinstance(given, dict):
        to, text = given.get('to') or given.get('recipient'), given.get('message')
        return (to, text) if to and isinstance(to, str) and text and isinstance(text, str) else None
    return talk.sent(given) if item['type'] == 'command_execution' else None


def result_tells(item):
    """A message that did not arrive is `completed` like any other, and T3 leaves a finished
    tool's result out: it has to be fetched. A command says it with its exit code"""
    return item['type'] == 'dynamic_tool' and item.get('status') == 'completed' and \
        bool(message_out(item))


def agent_name(name, colour, first=''):
    """first: what to copy before the name instead of its @"""
    lead = '' if ' ' in name else '@'
    shown = SOURCE % keep(first + ('' if lead else name[0])) + (lead or name[0]) if first \
        else lead or name[0]
    return (f'{CLICK % keep(name)}{BOLD}{colour or TEXT}{shown}{name if lead else name[1:]}'
            f'{RESET}{UNLINK}')


def said(text, limit, expanded, colour=''):
    rows = [aside('  ') + colour + r + RESET * bool(colour) for r in
            markdown(text, limit - 2, short=True)] if text.strip() else []
    if len(rows) > 6 and not expanded:
        n = len(rows) - 6
        rows[6:] = [f'{SKIP}  {FAINT}{fit(f"… {n} more line{"s" * (n > 1)}, ctrl-o", limit - 2)}{RESET}']
    return rows


def attached(message):
    """A line for each attachment. Images are numbered as [Image 1] in the text is"""
    out, images = [], 0
    for a in message.get('attachments') or []:
        images += a.get('type') == 'image'
        what = f'Image {images}' if a.get('type') == 'image' else 'File, see T3'
        out.append(f'{what}: {flow(clean(a.get("name") or "no name"))}')
    return out


def heard_block(item, limit, expanded, hue, more=''):
    """No ❯ and no box, which are Jacob's. Copied, it is the text as it came"""
    *parts, last = talk.parts(clean(item.get('text'), raw=True), item.get('messageId'))
    return [row for part in parts for row in (*heard_part(item, part, limit, expanded, hue), '')] + \
        heard_part(item, last, limit, expanded, hue, more)


def heard_part(item, text, limit, expanded, hue, more=''):
    who, end, text, note, before = talk.heard(text)
    if who:
        head = agent_name(who, hue(who), before + '[from ')
    else:
        head = aside(f'{BOLD}{TEXT}{"T3" if item.get("createdBy") == "system" else "an agent"}{RESET}')
    if end:
        head += f'{SOURCE % keep("] ")} {DIM}{end}{RESET}'
    if not who and item.get('queueSender'):
        head = aside(f'{BOLD}{TEXT}{item["queueSender"]}{RESET}')
    if item.get('queueLabel'):
        head += f'{DIM} · {item["queueLabel"]}{RESET}'
    rows = said(text + ('\n\n' + note if note and expanded else '') + more, limit, expanded)
    if rows and who:
        rows[0] = JOIN % keep(': ' if end else '] ') + rows[0]
    return [clip(f'{aside(f"{MAUVE}←{RESET} ")}{head}', limit)] + rows


def heard_lines(message, word, limit, hue, sender=''):
    """A line for each agent with words in it"""
    return [heard_line(message, part, word, limit, hue, sender) for part in talk.parts(
        clean(message.get('text'), raw=True), message.get('id'))]


def heard_line(message, text, word, limit, hue, sender):
    who, end, text, *_ = talk.heard(text)
    sender = sender or ('T3' if message.get('createdBy') == 'system' else 'an agent')
    head = agent_name(who, hue(who)) if who else f'{BOLD}{sender}{RESET}'
    label = f'{aside(f"{MAUVE}←{RESET} ")}{head}{DIM}{" " * bool(end)}{end} · {word}{RESET}'
    words = flow(text)
    if not words:
        return clip(label, limit)
    if width(label) + 16 > limit:
        short = trim('@' + who if who else sender, limit - len(word) - 16)
        label = f'{MAUVE}← {short} · {word}{RESET}' if short else f'{MAUVE}← {word}{RESET}'
    room = limit - width(label) - 1
    hint = ' ctrl-o' if width(words) > room and room >= 12 else ''
    return clip(f'{label} {trim(words, room - len(hint))}{FAINT}{hint}{RESET}', limit)


def sent_block(item, to, limit, hue):
    name, text = to
    failed = item.get('status') == 'failed' or item.get('outputIndicatesFailure') or item.get('exitCode')
    word = {'running': ' sending…', 'pending': ' waiting', 'waiting': ' waiting',
            'interrupted': ' stopped', 'cancelled': ' stopped'}.get(item.get('status'), '')
    word = ' failed' if failed else word
    why = ''
    if not failed and not word:
        lost, why = talk.lost(item.get('output'), item['type'] == 'dynamic_tool')
        word = lost and ' ' + lost
        failed = bool(lost)
    child, ink = item.get('subagent'), RED if failed else TEXT
    # No @ for a subagent: some other agent may have that name
    head = f'{OPEN % keep(child["childThreadId"])}{BOLD}{ink}' \
        f'{flow(clean(child.get("title")))}{RESET}{UNLINK}' if child else \
        f'{BOLD}{ink}pane {name}{RESET}' if name.isdigit() else \
        agent_name(name, RED if failed else hue(name))
    rows = said(text, limit, False)
    if failed:
        rows += body(why or tool_output(item), limit, False, RED)
    return [clip(f'{aside(f"{RED if failed else MAUVE}→{RESET} ")}{head}'
                 f'{aside((RED if failed else YELLOW) + word + RESET) if word else ""}', limit)] + rows


def subagent_block(item, limit, expanded):
    """now: what it does, there while it works. Its thread can go on after this item is done"""
    status, now = item.get('status'), item.get('now')
    works = now is not None or status in ('running', 'pending', 'waiting')
    failed = status == 'failed' and not works
    stopped = status in ('interrupted', 'cancelled') and not works
    mark, colour = ('?', PEACH) if item.get('asks') else ('◌', YELLOW) if works else \
        ('✗', RED) if failed else ('■', PEACH) if stopped else ('●', GREEN)
    title = flow(clean(item.get('title') or item.get('prompt') or 'no name'))
    word = (now or clean(item.get('progress'))) if works else 'stopped' if stopped else \
        '' if failed else clean(item.get('result'))
    word, began = flow(word), epoch(item.get('startedAt'))
    took = f' {spell(time.time() - began)}' if works and began else clock(item)
    room = limit - 8 - width(took)
    title = trim(title, max(room - 2 - width(word), room * 3 // 5) if word else room)
    word = trim(word, room - 2 - width(title))
    row = aside(f'{colour}{mark}{RESET} {BOLD}Agent{RESET} ') + TEXT + title
    if word:
        row += f'  {PEACH if item.get("asks") else FAINT}{word}'
    row += aside(FAINT + took) + RESET
    child = item.get('childThreadId')
    out = [OPEN % keep(child) + row + UNLINK if child else row]
    if expanded:
        out += body(clean(item.get('prompt'), raw=True).strip(), limit, True)
    if expanded and not works or failed:
        out += body(item.get('result'), limit, expanded, RED if failed else DIM)
    return out


PADDED = re.compile(r'(?:\x1b\[9003m)?( *)(?:\x1b\[9004m)?\x1b\[0m\Z')


def opening(text):
    """How a message starts, as plain words: one sentence, or two when the first says little"""
    text = re.sub(r'^\s*(```|~~~).*?(^\s*\1|\Z)', '', clean(text)[:2000], flags=re.M | re.S)
    text = re.sub(r'!?\[([^\]\n]*)\]\([^)\n]*\)', r'\1', text)
    text = re.sub(r'\*\*|__|`|^\s*(#+|>|[-*+]|\d+\.)\s+', '', text, flags=re.M)
    said = ''
    for part in re.split(r'(?<=[.!?:])\s+|\n+', text.strip()):
        said = f'{said} {part}'.strip()
        if len(said) >= 25:
            break
    return ' '.join(said.split()).rstrip(':')


def timed(item, rows, limit, sent=None):
    """A message with when it was said at the right end of its last row, or below that. Not
    copied. A narrow pane has it only where there is room. sent: T3's item says when it was read"""
    if item['type'] == 'user_message':
        at = epoch(sent or item.get('startedAt') or item.get('completedAt'))
    elif item['type'] == 'assistant_message' and item.get('status') not in ACTIVE:
        at = epoch(item.get('completedAt') or item.get('updatedAt'))
    else:
        at = 0
    if not rows or not at:
        return rows
    text, last = when(at) + ' ', rows[-1]
    back = USER_BG if last.startswith((USER_BG, SKIP + USER_BG)) else ''
    if back and (end := PADDED.search(last)):
        last, room = last[:end.start()], len(end[1])
    else:
        room = limit - width(last)
    if room > len(text) and COLUMN[:6] not in last:
        return [*rows[:-1], f'{last}{RESET * (not back)}{aside(" " * (room - len(text)) + FAINT + text)}{RESET}']
    if limit < 40:
        return rows
    return [*rows, f'{SKIP}{back}{" " * (limit - len(text))}{FAINT}{text}{RESET}']


def notice(item, limit, expanded=False, queued=''):
    """What woke the agent: something in the background is over, or T3 has cut it short"""
    mark, colour = {'completed': ('●', GREEN), 'failed': ('✗', RED), 'cancelled': ('■', PEACH)
                    }.get(item.get('outcome'), ('●', DIM))
    words = clean(item.get('summary')) or 'Something in the background has changed'
    if expanded:
        return bullet(words, limit, mark, colour) + body(item.get('detail'), limit, True)
    queued = queued and f' · {queued}'
    return [f'{colour}{aside(mark + " ")}{RESET}{DIM}{trim(flow(words), limit - 2 - len(queued))}'
            f'{aside(queued)}{RESET}']


def draw(item, limit, expanded, previous=None, accent=TEXT, hue=lambda name: ''):
    """Lines for one item. A type this has never heard of still shows, by its name.
    hue: an agent's colour by its name, '' while it is not known"""
    kind, status = item['type'], item.get('status')
    if kind in HIDDEN:
        return []
    if kind == 'user_message':
        extra = attached(item)
        missed = item.get('missed') or ''
        why = [PEACH + trim(f'  ⎿  {missed}: the turn was stopped first', limit) + RESET
               ] * bool(missed)
        if from_agent(item):
            return heard_block(item, limit, expanded, hue, ''.join('\n\n' + r for r in extra)) + why
        return user_block(item.get('text', ''), limit, *(DIM, DIM) * (missed == 'Not read')) + [
            f'{SKIP}{USER_BG}{DIM}  {row}{" " * (limit - 2 - width(row))}{RESET}'
            for row in (trim(row, limit - 4) for row in extra)] + why
    if kind == 'assistant_message':
        if not item.get('text'):
            return []
        return bullet(item['text'], limit, '●', accent, previous,
                      item.get('streaming') and status in ACTIVE)
    if kind == 'reasoning':
        text = clean(item.get('text')).strip()
        if not text:
            return []
        if expanded:
            return bullet(text, limit, '✻', FAINT)
        return [f'{FAINT}{aside("✻ ")}{trim(text.splitlines()[0], limit - 2)}{RESET}']
    if kind == 'proposed_plan':
        return [f'{MAUVE}Plan{RESET}'] + [aside('  ') + r for r in markdown(item['markdown'], limit - 2)]
    if kind == 'todo_list':
        steps = item.get('steps') or []
        done = sum(step.get('status') == 'completed' for step in steps)
        out = [f'{DIM}Plan  {GREEN}{done}{DIM}/{len(steps)}{RESET}']
        for step in item.get('steps') or []:
            state = step.get('status', '')
            mark = '✔' if state == 'completed' else '▸' if 'rogress' in state else '○'
            text = ' '.join(clean(step.get('step') or step.get('text')
                                  or step.get('title')).split())
            colour = FAINT if mark == '✔' else TEXT
            out.append(f'{colour}{aside(f"  {mark} ")}{trim(text, limit - 4)}{RESET}')
        return out
    if kind == 'user_input_request':
        out = []
        answers = (item.get('questionAnswer') or {}).get('answers') or {}
        for q in item.get('questions') or []:
            answer = answers.get(q['id'])
            answer = ', '.join(map(str, answer)) if isinstance(answer, list) else answer
            said = (f'{GREEN}{clean(answer)}' if answer is not None else f'{YELLOW}waiting'
                    if status in ('waiting', 'pending', 'running') else f'{FAINT}{status}')
            out += [aside(f'{YELLOW}?{RESET} ' if i == 0 else '  ') + r for i, r in
                    enumerate(wrap(tabs(clean(q['question'], raw=True)), limit - 2))] + [f'{aside("  ")}{said}{RESET}']
        return out
    if kind == 'approval_request':
        words = clean(item.get('prompt') or item.get('reason') or item.get('requestKind'), raw=True)
        if expanded:
            return [aside(f'{YELLOW}! {RESET}' if i == 0 else '  ') + row for i, row in
                    enumerate(wrap(tabs(words), limit - 2))] + [f'{SKIP}  {DIM}{status}{RESET}']
        return [f'{YELLOW}{aside("! Permission: ")}{trim(flow(words), limit - 24)}'
                f'{aside(f" {DIM}{status}")}{RESET}']
    if kind == 'notification':
        return notice(item, limit, expanded)
    if kind == 'run_interrupt_result':
        return [f'{PEACH}■ Stopped{RESET}']
    if kind == 'error':
        words = clean((item.get('failure') or {}).get('message') or 'failed')
        return [f'{RED}{aside("✗ " if i == 0 else "  ")}{r}{RESET}' for i, r in
                enumerate(wrap(words, limit - 2))]
    if kind == 'system_notice':
        colour = {'error': RED, 'warning': YELLOW}.get(item.get('level'), DIM)
        rows = [r for line in clean(item['message']).strip().split('\n')
                for r in wrap(line, limit - 2)]
        rows = rows if expanded or len(rows) <= 4 else rows[:3] + [SKIP + '… ctrl-o']
        return [f'{colour}{aside("ℹ " if i == 0 else "  ")}{r}{RESET}' for i, r in enumerate(rows)]
    to = not expanded and message_out(item)
    if to:
        return sent_block(item, to, limit, hue)
    if kind == 'subagent':
        return subagent_block(item, limit, expanded)
    title = item.get('title')
    # The question itself is an item of its own
    if title in ('Workspace ready', 'AskUserQuestion') and status != 'failed':
        return []
    name = trim(tool_name(item), max(limit // 2, 8))
    given = arguments(item)
    words = '\n'.join(told(*a) for a in given) or clean(tool_words(item), raw=True).strip()
    room = limit - width(name) - 10
    line = gist(item, given) if given else flow(words)
    about = ' '.join(clean(item.get('description')).split()) if kind == 'command_execution' else ''
    about = '' if about == ' '.join(words.split()) else about
    whole = expanded and bool(words) and bool(about or '\n' in words or width(words) > room)
    failed = status in ('failed',) or item.get('outputIndicatesFailure') or item.get('exitCode')
    running = status in ('running', 'pending', 'waiting')
    mark, colour = ('✗', RED) if failed else ('◌', YELLOW) if running else \
        ('■', PEACH) if status in ('interrupted', 'cancelled') else ('●', GREEN)
    lead = aside(f'{colour}{mark}{RESET} ')
    # The agent's own words for a command, and never without the command: they may not be true
    own_row = bool(about) and not expanded and (failed or running)
    if about and not own_row and not expanded:
        about = trim(about, max(room - 2 - width(line), room * 3 // 5))
        line = f'{about}{FAINT}  {trim(line, room - 2 - width(about))}'
    elif about:
        command, line = line, about
    # The name is ours. A copied command has to run as it is
    label = f'{BOLD}{name}{RESET} '
    out = [f'{SKIP * whole}{lead}{aside(label) if words else label}'
           f'{DIM}{trim(line, room)}'
           f'{aside(FAINT + clock(item))}{RESET}']
    if kind == 'file_change' and limit >= 38:
        plus = clean(item.get('additions', 0))
        minus = clean(item.get('deletions', 0))
        name = trim(clean(item.get('fileName')), limit - 12 - width(plus + minus))
        out = [f'{lead}{aside(f"{BOLD}Edit{RESET} ")}{name}'
               + aside(f'  {GREEN}+{plus}{RESET} {RED}-{minus}{RESET}')]
    if whole:
        out += body(words, limit, True)
    if own_row:
        out.append(f'{aside(f"  {RULE}│{RESET} ")}{TEXT}{trim(command, limit - 4)}{RESET}')
    diff = item.get('diffStr')
    if diff and expanded:
        for line in clean(diff, raw=True).splitlines():
            tone = GREEN if line[:1] == '+' else RED if line[:1] == '-' else DIM
            out.append(f'{aside(f"  {RULE}│{RESET} ")}{tone}{trim(tabs(line), limit - 4)}{RESET}')
    elif not expanded and not failed and not running:
        pass  # done, and one line is enough
    elif item.get('outputOmitted'):
        out.append(f'{SKIP}  {RULE}│{RESET} {FAINT}output, ctrl-o{RESET}')
    else:
        out += body(tool_output(item), limit, expanded, RED if failed else DIM, tail=running)
    return out
