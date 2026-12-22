"""Guarded WezTerm submission and one-shot Codex waits for wz."""
import ctypes
import json
import os
import select
import subprocess
import sys
import time

from codex_fleet import BIN, CC, ID, RECORDS, STATE, check, data, row_for, verify


def attributed(text):
    pane = os.getenv('WEZTERM_PANE', '')
    if pane.isdigit():
        try:
            row = row_for(pane)
        except (subprocess.CalledProcessError, ValueError):
            return text
        native = os.getenv('CODEX_THREAD_ID') or os.getenv('CLAUDE_CODE_SESSION_ID')
        if row[4] == pane and (not native or row[0] == native):
            return f'[from {row[1]}] {text}'
    return text


def receipt_reader(sid, text):
    """Take a cursor before Enter. Activity or an older identical prompt cannot count."""
    record = RECORDS / (sid + '.json')
    if record.exists():
        before = data(record).get('promptAt', 0)

        def submitted():
            r = data(record)
            if (r.get('sessionId') == sid and r.get('promptAt', 0) > before
                    and r.get('request') == text):
                return 'Codex UserPromptSubmit'
        return submitted

    paths = list((CC / 'projects').glob('*/' + sid + '.jsonl'))
    check(len(paths) == 1, 'need one Claude transcript for a receipt')
    path, = paths
    stat = path.stat()
    offset = stat.st_size

    def received():
        nonlocal offset
        with path.open('rb') as stream:
            current = os.fstat(stream.fileno())
            check(current.st_ino == stat.st_ino and current.st_size >= offset,
                  'Claude transcript replaced')
            stream.seek(offset)
            queued = False
            for line in stream:
                if not line.endswith(b'\n'):
                    break
                offset += len(line)
                row = json.loads(line)
                if row.get('sessionId') != sid or row.get('isSidechain'):
                    continue
                if (row.get('type') == 'queue-operation'
                        and row.get('operation') == 'enqueue' and row.get('content') == text):
                    queued = True
                if (row.get('type') == 'user'
                        and row.get('message', {}).get('content') == text):
                    return 'Claude user prompt'
                item = row.get('attachment', {})
                if (row.get('type') == 'attachment' and item.get('type') == 'queued_command'
                        and item.get('prompt') == text):
                    return 'Claude queued prompt'
            if queued:
                return 'queued'
    return received


def prepare(pane, sid, mode, action, text, timeout=''):
    check(mode in ('message', 'compose', 'force'), 'invalid send mode')
    check(action in ('paste', 'submit', 'receipt'), 'invalid send action')
    check(text.strip(), 'empty message')
    text = attributed(text)
    timeout = int(timeout or os.getenv('WZ_SUBMIT_WAIT', '6'))
    check(timeout > 0, 'need a positive timeout in seconds')
    row = verify(pane, sid, mode)
    # The hook bounds its request at 8000 characters. Never compare a prefix.
    reader = None
    if action == 'receipt':
        check(len(text) < 8000, 'receipt needs fewer than 8000 characters with sender')
        reader = receipt_reader(sid, text)
    return row, text, timeout, reader


def send(pane, sid, mode, action, text, timeout=''):
    """Sent means submitted, as with SendMessage. A draft waits for Jacob."""
    try:
        prepared = prepare(pane, sid, mode, action, text, timeout)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f'refused: {error}') from None
    deliver(mode, action, *prepared)


def deliver(mode, action, row, text, timeout, reader, *, handover=False):
    sid, name, pane = row[0], row[1], row[4]
    cmd = [BIN / 'wzcli', 'send-text', '--pane-id', pane]
    # A Windows probe once swallowed piped keys. Pass both parts as arguments.
    check(subprocess.run([*cmd, '--', text], stdin=subprocess.DEVNULL).returncode == 0,
          'paste failed, inspect the prompt before retrying')
    if action == 'paste':
        print(f'pasted only into {name}, not sent', file=sys.stderr)
        return
    if mode == 'compose':
        mode = 'submit'
    for attempt in range(1 if reader else 2):
        current = verify(pane, sid, mode)
        if current[6] != row[6] or current[8] != row[8]:
            raise ValueError('receiver restarted, check the prompt before retrying')
        if attempt and (current[2] != row[2] or current[7] != row[7]):
            raise ValueError('receiver changed, check the prompt before retrying')
        check(subprocess.run([*cmd, '--no-paste', '--', '\r'],
                             stdin=subprocess.DEVNULL).returncode == 0,
              'Enter failed, check the prompt before retrying')
        if not reader and current[2] not in ('idle', 'errored'):
            print(f'submitted to {name} ({current[2]}, queue unconfirmed)')
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if reader:
                evidence = reader()
                if evidence == 'queued' and handover:
                    # A reserved transfer needs the prompt itself, not just an enqueue.
                    evidence = None
                if evidence == 'queued':
                    print(f"queued in {name}'s prompt queue (not yet read)")
                    return 'queued'
                if evidence:
                    print(f'confirmed by {evidence} for {name}')
                    return 'confirmed'
            else:
                latest = row_for(sid)
                check(latest[4] == pane, 'receiver moved, check submission')
                if latest[2] != current[2] or latest[7] != current[7]:
                    print(f'submitted to {name} (activity, receipt unconfirmed)')
                    return
            time.sleep(0.1)
    if reader:
        raise ValueError(f'no receipt from {name} in {timeout}s, check before resending')
    raise ValueError(f'no activity after trying Enter again, message to {name} '
                     'may still be sitting in its prompt')


def state_watch():
    """A fd readable after a rename into STATE, and a drain for it: inotify, else kqueue.
    The directory is watched before the first read, so a Stop between them still wakes"""
    if sys.platform == 'darwin':
        kq = select.kqueue()
        dfd = os.open(STATE, os.O_RDONLY)
        kq.control([select.kevent(dfd, select.KQ_FILTER_VNODE, select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                  select.KQ_NOTE_WRITE)], 0)
        return kq.fileno(), lambda: kq.control(None, 16, 0), lambda: (kq.close(), os.close(dfd))
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    check(fd >= 0, 'cannot initialise inotify')
    moved_to = 0x80
    if libc.inotify_add_watch(fd, os.fsencode(STATE), moved_to) < 0:
        os.close(fd)
        check(False, 'cannot watch Codex state')
    return fd, lambda: os.read(fd, 65536), lambda: os.close(fd)


def wait_codex(pane, sid, state, timeout):
    """The hook atomically replaces the pane state after publishing the registry."""
    check(pane.isdigit() and ID.fullmatch(sid), 'invalid wait target')
    deadline = time.monotonic() + int(timeout)
    fd, drain, close = state_watch()
    try:
        while True:
            row = row_for(sid)
            check(row[0] == sid and row[4] == pane, 'wait target changed')
            if state == 'finished':
                record = data(RECORDS / (sid + '.json'))
                if row[2] == 'idle' and record.get('lastAt') == int(row[7]):
                    print('finished')
                    return
            elif row[2].startswith(state):
                print(row[2])
                return
            remaining = deadline - time.monotonic()
            check(remaining > 0 and select.select([fd], [], [], remaining)[0],
                  f'wait timed out after {timeout}s, {row[1]} is {row[2]}')
            drain()
    finally:
        close()
