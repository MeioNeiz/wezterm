"""What reached a session after its handover froze it.

Hooks block each prompt to a frozen source, but Claude still moves statusUpdatedAt for one,
and T3 counts a turn: both look like work. Claude's transcript tells them apart. A native
Codex moves nothing. A T3 Codex cannot be told apart and refuses. Codex keeps no text of a
blocked prompt, so its hook does (`keep`)."""
import json
import os
import re
import time
from datetime import datetime

from codex_fleet import CC, ID, ROOT, check

TAIL = 8 << 20
NEAR = 2000  # ms from the block to the idle that follows it: 24 when measured
KEPT = ROOT/'frozen'
# All that may follow the freeze. Whatever is not here is work, or not known to be none
UNTIMED = ('agent-name', 'ai-title', 'atis-latch', 'bridge-session', 'cost-state', 'custom-title',
           'data-flow-records', 'last-prompt', 'mode', 'permission-mode', 'session-owner')
SYSTEM = ('informational', 'stop_hook_summary', 'turn_duration')
QUEUE = ('enqueue', 'dequeue', 'remove')


def rows(sid, since):
    """[(ms, row)] from the first row after `since`, in the file's order. Claude also writes
    rows late, with an older time: past that first row an old time proves nothing"""
    check(ID.fullmatch(sid), 'invalid session id')
    path = next((CC/'projects').glob(f'*/{sid}.jsonl'), None)
    check(path, 'no transcript to tell what it was')
    with path.open('rb') as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - TAIL))
        if size > TAIL:
            f.readline()
        text = f.read()
    out, whole, reaches, begun = [], text.endswith(b'\n'), size <= TAIL, False
    for line in text.splitlines():
        try:
            r = json.loads(line)
            stamp = r.get('timestamp')
            at = datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() * 1000 if stamp else None
        except (ValueError, TypeError, AttributeError):
            r, at = {'type': 'unreadable'}, None
        if at is not None and at <= since and not begun:
            out, reaches = [], True
        else:
            begun = begun or at is not None
            out.append((at, r))
    check(whole and reaches, 'its transcript is cut off')
    return out


def is_block(r):
    ending = r.get('promptSubmitEnding')
    ending = ending.get('ending') if isinstance(ending, dict) else None
    return (r.get('subtype') == 'informational' and isinstance(ending, dict)
            and ending.get('kind') == 'blocked_by_hook')


def harmless(at, r):
    kind = r.get('type')
    if at is None:
        return kind in UNTIMED
    return (kind == 'system' and r.get('subtype') in SYSTEM
            or kind == 'queue-operation' and r.get('operation') in QUEUE)


def only_blocked(sid, since, clock=None):
    """How many blocked prompts, if they are all it saw since. `clock` is where its idle
    status stands now, which the last of them has to explain"""
    seen = rows(sid, since)
    for at, r in seen:
        if not harmless(at, r):
            when = f' at {datetime.fromtimestamp(at / 1000):%H:%M:%S}' if at else ''
            raise ValueError(f"its transcript has {r.get('type')} {r.get('subtype') or ''}".rstrip() + when)
    blocks = [at for at, r in seen if is_block(r)]
    check(blocks and (clock is None or abs(clock - blocks[-1]) <= NEAR), 'not a blocked message')
    return len(blocks)


def keep(sid, text):
    KEPT.mkdir(parents=True, exist_ok=True)
    with open(os.open(KEPT/sid, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a') as f:
        f.write(json.dumps(dict(at=int(time.time() * 1000), text=text)) + '\n')


def sender(text):
    m = re.search(r'^<cross-session-message[^>]* from-name="([^"]*)"', text) or \
        re.match(r'\[from ([^\]]+)\]', text)
    return m[1] if m else 'unnamed sender'


def missed(sid, since):
    """[(sender, text)] of what it was sent and never read"""
    texts, blocks = [], 0
    if (KEPT/sid).exists():
        kept = [json.loads(line) for line in (KEPT/sid).read_text().splitlines()]
        texts = [k['text'] for k in kept if k['at'] > since]
    elif next((CC/'projects').glob(f'*/{sid}.jsonl'), None):
        seen = [r for _, r in rows(sid, since)]
        texts = [r['content'] for r in seen if r.get('type') == 'queue-operation'
                 and r.get('operation') == 'enqueue' and isinstance(r.get('content'), str)]
        blocks = sum(map(is_block, seen))
    out = [(sender(t), t) for t in texts if not t.startswith('<task-notification')]
    # What is typed never queues, and Claude keeps no text of it then
    return out + [('unnamed sender', '(text not kept by Claude)')] * (blocks - len(texts))
