"""Codex display names: the fleet's titler, else native. Never use these as fleet addresses."""
import json
import os
import re
import shutil
import subprocess as sp

from codex_fleet import CDX, ID, RECORDS, ROOT, atomic, data, read

TITLES = ROOT/'titles'
TITLE_MODEL = 'gpt-6-luna'
# Codex's own titler is fixed to imperative verbs on the first prompt, so a handover
# or coordinator assignment got named after its boilerplate ("Accept handover brief")
TITLE_PROMPT = (
    'Name this coding session for a terminal tab, the way a person would label the topic. '
    '2 to 5 words, a noun phrase (not a command, no leading verb). Sentence case: capital '
    'only on the first word, proper nouns, acronyms and code terms, as in "OAuth token '
    'refresh" or "CSV parser errors". Say what the work is about, never '
    'the process around it (handover, brief, assignment, accept, task). '
    'Reply with the title only.\n\nSession:\n')


def label(value, limit=80):
    if not isinstance(value, str):
        return ''
    text = ' '.join(value.split()).replace('—', '-').replace('–', '-')
    text = re.sub(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]', '', text)
    return text if len(text) <= limit else text[:limit-1].rstrip() + '…'


def native(wanted):
    """id: (latest name, rows). One pass over the append-only index; ignore partial writes."""
    result = {}
    try:
        with (CDX/'session_index.jsonl').open('rb') as index:
            for line in index:
                if not line.endswith(b'\n'):
                    break
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(row, dict) and isinstance(row.get('id'), str) and row['id'] in wanted:
                    rows = result.get(row['id'], ('', 0))[1] + 1
                    result[row['id']] = (label(row.get('thread_name')), rows)
    except OSError:
        pass
    return result


def topics(ids):
    """Codex titles each thread once; a second index row is Jacob's /rename and wins."""
    wanted = {sid for sid in ids if ID.fullmatch(sid) and (RECORDS/(sid+'.json')).is_file()}
    result = {}
    if not wanted:
        return result
    names = native(wanted)
    for sid in wanted:
        name, rows = names.get(sid, ('', 0))
        own = label(read(TITLES/sid)) if rows < 2 else ''
        if own or name:
            result[sid] = own or name
    return result


def name_thread(sid, again=False):
    """Once per thread, detached from the first UserPromptSubmit. ~3s, a few k luna tokens."""
    r = data(RECORDS/(sid+'.json'))
    if r.get('sessionId') != sid:
        return
    # A native name this early was given before the first prompt: Codex's titler is later
    if not again and ((TITLES/sid).exists() or sid in native({sid})):
        return
    token = r.get('inherited') or ''
    text = read(ROOT/'briefs'/(token+'.md')) if ID.fullmatch(token) else ''
    text = (text or r.get('task') or '')[:2000]
    codex = shutil.which('codex')
    if not text.strip() or not codex:
        return
    env = {k: v for k, v in os.environ.items()
           if k not in ('WEZTERM_PANE', 'WEZTERM_REMOTE_PANE', 'CODEX_THREAD_ID')}
    try:
        out = sp.run([codex, 'exec', '--ephemeral', '--skip-git-repo-check', '--ignore-user-config',
                      '-s', 'read-only', '-m', TITLE_MODEL, '-c', 'model_reasoning_effort=low',
                      TITLE_PROMPT + text], cwd=ROOT, env=env, stdin=sp.DEVNULL,
                     capture_output=True, text=True, timeout=90).stdout
    except (OSError, sp.TimeoutExpired):
        return
    lines = [x for x in out.splitlines() if x.strip()]
    title = label(lines[-1].strip(' "\'`.'), 60) if lines else ''
    if title:
        atomic(TITLES/sid, title + '\n')
