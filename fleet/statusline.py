"""Opt-in local Codex footer. Only resources/read renders the displayed thread."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

from codex_fleet import (BIN, CC, CDX, ID, LIVE, check, codex_argv, data,
                         launch_options, run, valid)
from context_budget import levels
from topics import TITLES, label, topics

SERVER = 'wezterm-fleet'
URI = 'ui://wezterm-fleet/footer'
TOOL = {
    'name': 'statusline', 'title': 'WezTerm Fleet',
    'description': 'Display the current thread in the Codex footer.',
    'inputSchema': {'type': 'object', 'properties': {}},
    '_meta': {'openai/ui': {'entrypoints': [{'type': 'statusline', 'resourceUri': URI}]}},
}


def set_name(name):
    name = name.lower()
    check(re.fullmatch('[a-z0-9][a-z0-9_.-]{1,48}', name) and not name.isdigit()
          and not ID.fullmatch(name), 'use a short fleet name such as repo-review')
    for line in run('cc-roster').splitlines():
        check(line.split('\t')[1] != name, f'{name} is already in use')
    os.environ['CC_CODEX_NAME'] = name


def launch(args):
    """Keep provider selection local to this invocation. Pass CLI args intact."""
    if args[:1] == ['--pick-name']:
        os.environ.pop('CC_CODEX_NAME', None)
        while name := input('Fleet name (Enter for automatic)  ').strip():
            try:
                set_name(name)
                break
            except ValueError as error:
                print(error, file=sys.stderr)
        args = args[1:]
    elif args[:1] == ['--name']:
        check(len(args) > 1 and args[1], '--name needs a fleet address')
        set_name(args[1])
        args = args[2:]
    command = json.dumps(str(BIN/'cc-codex'), ensure_ascii=False)
    os.execvp('codex', [*codex_argv(),
        '-c', f'mcp_servers.{SERVER}={{command={command},args=["footer"]}}',
        '-c', f'tui.status_line_provider={{server="{SERVER}",tool="{TOOL["name"]}"}}',
        *launch_options(args)])


def lines(path):
    try:
        return path.read_text().splitlines()
    except (OSError, UnicodeError):
        return []


# Same slots as bin/cc-colour. Read pins on every refresh so a repaint takes effect.
HUES = 'pink mauve blue sapphire teal green yellow peach maroon'.split()
COLOURS = 'f5c2e7 cba6f7 89b4fa 74c7ec 94e2d5 a6e3a1 f9e2af fab387 eba0ac'.split()
MUTED = 'ad5895 8966b3 5676ac 497d94 3f8076 468341 897344 9b6b4d af5e6b'.split()


def colours(sid):
    if not ID.fullmatch(sid):
        return 'status-thread', 'status-metadata'
    slot = int(sid[:8], 16) % len(HUES)
    for path in (CC/'session-colours-auto', CC/'session-colours'):
        for line in lines(path):
            key, _, hue = line.partition('\t')
            if key == sid and hue in HUES:
                slot = HUES.index(hue)
    return '#' + COLOURS[slot], '#' + MUTED[slot]


def registration(sid):
    # The MCP process can outlive a thread switch. Never identify it by inherited env.
    if ID.fullmatch(sid):
        for path in LIVE.glob('*.json'):
            try:
                r = data(path)
                if (r['sessionId'] == sid and path.stem.isdigit() and r['pane'] == path.stem
                        and r['status'] != 'ended' and valid(r)):
                    return r
            except (OSError, KeyError, IndexError, ValueError, TypeError):
                continue
    return {}


@lru_cache(maxsize=8)
def indexed_title(sid, revision):
    # Refreshes every second. Scan only after the index or the fleet's title changes.
    return label(topics([sid]).get(sid), 38)


def branch(cwd):
    """Read symbolic HEAD for ordinary repos and linked worktrees without a git fork."""
    root = Path(cwd)
    if not root.is_absolute():
        return ''
    for folder in (root, *root.parents):
        git = folder/'.git'
        try:
            if git.is_file():
                pointer = git.read_text().strip()
                if not pointer.startswith('gitdir: '):
                    return ''
                git = folder/pointer.removeprefix('gitdir: ')
            if git.is_dir():
                head = (git/'HEAD').read_text().strip()
                prefix = 'ref: refs/heads/'
                return label(head.removeprefix(prefix), 24) if head.startswith(prefix) else ''
        except (OSError, UnicodeError):
            return ''
    return ''


def text(value, colour, bold=False):
    return {'type': 'text', 'props': {'color': colour, 'maxLines': 1,
            'weight': 'bold' if bold else 'normal'}, 'children': [value]}


def pane_columns(live):
    # The provider speaks stdio over pipes. Query only the verified foreground
    # terminal's geometry, never its contents. A resize needs no new hook event.
    try:
        tty = os.readlink(f"/proc/{live['pid']}/fd/0")
        if re.fullmatch(r'/dev/pts/[0-9]+', tty):
            fd = os.open(tty, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK | os.O_NOFOLLOW)
            try:
                return os.get_terminal_size(fd).columns or 90
            finally:
                os.close(fd)
    except OSError:
        pass
    return 90


def cells(value):
    # Conservative for combining sequences. Reserve two cells for wide glyphs.
    return sum(2 if unicodedata.east_asian_width(c) in 'FW' else 1 for c in value)


def row_width(items):
    width = max(0, len(items) - 1)  # one gap between each pair, including spacers
    for item in items:
        if item['type'] != 'spacer':
            width += cells(item['children'][0])
        if item['type'] == 'badge':
            width += 4
    return width


def compact(items, budget, detail, extras):
    # Identity, remaining context, progress and alerts are never shortened.
    # If those alone overflow, let the TUI wrap between fields.
    room = budget - row_width(items) - 1
    if room >= 6:
        value = detail['children'][0]
        if cells(value) > room:
            remaining = room - 1
            for index, char in enumerate(value):
                remaining -= cells(char)
                if remaining < 0:
                    value = value[:index].rstrip() + '…'
                    break
        items.append({**detail, 'children':[value]})
    for extra in extras:
        if row_width([*items, extra]) <= budget:
            items.append(extra)
    return items


def context(thread, live, muted, bright):
    ctx = thread.get('usage', {}).get('context', {})
    pct, window, used = (ctx.get(k) for k in ('used_percentage', 'context_window_size', 'used_tokens'))
    if type(window) is not int or window <= 0:
        window = None
    if type(used) is not int or used < 0:
        used = None
    if type(pct) not in (int, float) or not 0 <= pct <= 100:
        if used is None or not window:
            return [], []
        pct = min(100, used * 100 // window)
    pct = round(pct)
    summary = f'{pct}% used · {100-pct}% left'
    colour = muted
    fields = []
    if window:
        if used is not None:
            model = thread.get('model', {}).get('id') or live.get('model') or ''
            soft, firm, _ = levels('codex', model, live.get('role'), window)
            if used >= soft:
                colour = '#f38ba8' if used >= firm else '#f9e2af'
            fields.append(text(f'{used:,}/{window:,}', colour))
        else:
            fields.append(text(f'{window:,} window', colour))
    remaining = text(f'{100-pct}% left', bright if colour == muted else colour, True)
    return [text(summary, colour), *fields], [remaining]


def render(state):
    thread = state.get('thread') or {}
    sid = thread.get('id') or ''
    live = registration(sid)
    bright, muted = colours(sid)
    cwd = thread.get('workspace', {}).get('cwd') or ''
    folder = label(Path(cwd).name, 22)
    title = label(thread.get('name'), 38)
    if live:
        try:
            st = (CDX/'session_index.jsonl').stat()
            own = (TITLES/sid).stat().st_mtime_ns if (TITLES/sid).exists() else 0
            title = indexed_title(sid, (st.st_ino, st.st_mtime_ns, st.st_size, own)) or title
        except OSError:
            pass
    topic = text(title or folder or 'Codex', bright, True)
    badges, progress_items, notes = [], [], []
    if live.get('status') == 'waiting':
        automatic = live.get('reviewer') == 'auto_review'
        badges.append({'type':'badge', 'props':{'color':'info' if automatic else 'warning'},
                      'children':['reviewing' if automatic else 'approval']})
    if live:
        for line in lines(CC/'fleet/notes.tsv'):
            fields = line.split('\t')
            if len(fields) != 5 or fields[0] != sid:
                continue
            _, _, flags, progress, note = fields
            if 'hold' in flags.split(','):
                badges.append({'type':'badge', 'props':{'color':'warning'}, 'children':['on hold']})
            if progress != '-':
                progress_items.append(text(label(progress, 14), '#f9e2af', True))
            if note != '-':
                notes.append(text('▸ ' + label(note, 32), '#f9e2af'))
            break
    items = [topic, *badges, *progress_items, *notes]
    if title and folder and title != folder:
        items.append(text(folder, muted))
    extras = []
    if live and cwd == live.get('cwd') and (ref := branch(cwd)):
        extras.append(text('⎇ ' + ref, muted))
    model = thread.get('model', {})
    engine = ' '.join(filter(None, [label(model.get('display_name') or model.get('id'), 26),
                                    label(model.get('reasoning_level'), 10)]))
    if engine:
        extras.append(text(engine, muted))
    items.extend(extras)
    usage, remaining = context(thread, live, muted, bright)
    address_items = []
    if name := live.get('name'):
        address = re.sub(r'\s+', '-', name.strip()).lower()
        if address and label(address) == address:
            address_items.append(text('@' + address, bright, True))
    right = usage + address_items
    if right:
        items.extend([{'type': 'spacer'}, *right])
    if live:
        columns = pane_columns(live)
        budget = columns - 6  # leave space for the TUI margins
        if columns <= 90 or row_width(items) > budget:
            priority = address_items + remaining + progress_items + badges
            items = compact(priority, budget, notes[0] if notes else topic, extras)
    return {'type':'row', 'props':{'gap':1, 'rowGap':0, 'wrap':'wrap'}, 'children':items}


def respond(method, params):
    if method == 'initialize':
        return {'protocolVersion':'2025-06-18', 'capabilities':{'resources':{}, 'tools':{}},
                'serverInfo':{'name':SERVER, 'version':'1.0'}}
    if method == 'ping':
        return {}
    if method == 'tools/list':
        return {'tools':[TOOL]}
    if method == 'tools/call' and params.get('name') == TOOL['name']:
        return {'content':[{'type':'text', 'text':'Choose WezTerm Fleet in /statusline.'}]}
    if method == 'resources/list':
        return {'resources':[{'name':'footer', 'uri':URI, 'mimeType':'application/json'}]}
    if method == 'resources/templates/list':
        return {'resourceTemplates':[]}
    if method == 'resources/read' and params.get('uri') == URI:
        state = params.get('_meta', {}).get('com.openai/codex-statusline-state', {})
        return {'contents':[{'uri':URI, 'mimeType':'application/json',
                             'text':json.dumps(render(state), ensure_ascii=False)}]}
    if method in ('tools/call', 'resources/read'):
        raise ValueError
    raise KeyError


def serve():
    for line in sys.stdin.buffer:
        reply = {'jsonrpc':'2.0', 'id':None}
        try:
            req = json.loads(line)
            if not isinstance(req, dict) or not isinstance(req.get('method'), str):
                reply['error'] = {'code':-32600, 'message':'Invalid request'}
            elif 'id' not in req:
                continue
            else:
                reply['id'] = req['id']
                reply['result'] = respond(req['method'], req.get('params', {}))
        except json.JSONDecodeError:
            reply['error'] = {'code':-32700, 'message':'Parse error'}
        except KeyError:
            reply['error'] = {'code':-32601, 'message':'Method not found'}
        except (ValueError, TypeError, AttributeError, UnicodeError):
            reply['error'] = {'code':-32602, 'message':'Invalid parameters'}
        print(json.dumps(reply), flush=True)
