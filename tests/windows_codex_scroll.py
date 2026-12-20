"""Time wheel reports to the first completed redraw in an offline Codex PTY."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from time import monotonic, sleep
from uuid import uuid4

from windows_typing import ESC, codex_home, read, ready, report, terminal


def transcript(home):
    now = datetime.now(timezone.utc)
    stamp = now.strftime('%Y-%m-%dT%H:%M:%S.000Z')
    sid = str(uuid4())
    sessions = home / 'sessions' / now.strftime('%Y/%m/%d')
    sessions.mkdir(parents=True)
    name = f"rollout-{now.strftime('%Y-%m-%dT%H-%M-%S')}-{sid}.jsonl"
    with (sessions / name).open('x') as output:
        def event(kind, **payload):
            print(json.dumps(dict(timestamp=stamp, type=kind, payload=payload)),
                  file=output)

        event('session_meta', id=sid, timestamp=stamp, cwd=str(home),
              originator='codex_cli_rs', cli_version='0.179.0', source='cli',
              model_provider='fixture')
        for i in range(30):
            body = '\n\n'.join(f'Row{j:04d} here is some numbered text'
                               for j in range(i * 10, i * 10 + 10))
            event('event_msg', type='user_message', message=f'Group {i}',
                  images=[], local_images=[], text_elements=[])
            event('event_msg', type='agent_message', message=body)
            event('event_msg', type='task_complete', last_agent_message=body)
    return sid


def numbers(data):
    # A differential redraw can leave the initial R in place.
    return [int(x) for x in re.findall(rb'ow([0-9]{4})', ESC.sub(b'', data))]


def wheel(fd):
    data = b''
    start = monotonic()
    os.write(fd, b'\x1b[<64;30;15M')
    while monotonic() - start < 1:
        data += read(fd, .1)
        elapsed = monotonic() - start
        # A one-line scroll can expose just a blank separator. Wait for
        # synchronised output to finish, then check movement across the run.
        if b'\x1b[?2026l' in data:
            return numbers(data), elapsed * 1000
    raise RuntimeError('No completed redraw')


def main(home):
    codex_home(home)
    command = [shutil.which('codex'), '--no-daemon']
    with terminal(home, command + ['--no-alt-screen']) as fd:
        inline = ready(fd, True)
        assert b'\x1b[?1049h' not in inline and b'\x1b[?1006h' not in inline

    with terminal(home, command + ['resume', transcript(home)]) as fd:
        data = ready(fd, True)
        assert b'\x1b[?1049h' in data and b'\x1b[?1006h' in data
        first = min(numbers(data))
        seen = []
        samples = []
        for _ in range(40):
            rows, ms = wheel(fd)
            seen.extend(rows)
            samples.append(ms)
            sleep(.08)
        assert min(seen) < first
        print(f'Earliest numbered text changed from {first} to {min(seen)}')
        report({'codex-wheel': samples})


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='wheel-') as folder:
        main(Path(folder))
