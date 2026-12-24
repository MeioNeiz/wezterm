"""T3 agents in the coordinator's ledger. It follows one by its thread and asks T3 each time:
the pane may be closed and Claude let go while the thread lives on, so a missing pane or
roster row says nothing about it."""
import os
from pathlib import Path

import t3_link
from codex_fleet import CC, TRANSFERS, check
from t3_view import clean, epoch, fold

ALLOWED = {'actor': ('busy', 'idle', 'shell'), 'successor': ('busy', 'idle', 'shell'),
           'source': ('idle', 'errored'), 'to': ('idle', 'errored')}


class Away(ValueError):
    """T3 did not answer. Its agents may be working or not"""


class Gone(ValueError):
    """T3 answers, and the thread is archived or deleted"""


class Row(list):
    """The roster's nine columns, from T3. Its pane is '-' while none shows the thread"""
    thread = driver = ''
    state = None


link = None


def close():
    global link
    if link:
        link.client.close()
    link = None


def ask(question):
    """One connection for the whole command: each costs a login and a logout"""
    # Here and not at the top: a prompt hook reads the ledger too, and never asks T3
    from t3_client import T3Error
    global link
    try:
        if link and not link.client.link_up.is_set():
            close()
        if not link:
            link = t3_link.asking().__enter__()
        return question(link)
    except (T3Error, OSError) as error:
        close()
        raise Away(f'T3 does not answer, nothing assumed about its agents: {error}') from None


def thread_of(row):
    return getattr(row, 'thread', '')


def folder(t3, thread):
    project = t3.shell.projects.get(thread.get('projectId'), {})
    return thread.get('worktreePath') or project.get('workspaceRoot') or ''


def shape(t3, t):
    at = t3_link.STATES.get(t.state(), 'unknown')
    if at == 'idle' and t.queued():
        at = 'busy'
    pane = next((str(r['pane']) for r in t3_link.links() if r['thread'] == t.id), '-')
    born = int(epoch(t.thread.get('createdAt') or '') * 1000)
    row = Row([t.sid() or '', fold(t3_link.named(t.thread)), at, '', pane, folder(t3, t.thread),
               '-', str(int(t.ran() * 1000) or born), str(born)])
    row.thread, row.state = t.id, t
    row.driver = 'codex' if t.driver() == 'codex' else 'claude'
    return row


def live(thread):
    def question(t3):
        if thread not in t3.shell.threads:
            raise Gone(f'T3 has archived or deleted the thread {thread}')
        return shape(t3, t3.thread(thread))
    return ask(question)


def named(want):
    """By name or session, with a pane or without"""
    return ask(lambda t3: shape(t3, t3_link.find(t3, want)))


def current(row):
    """T3's own answer for a roster row whose session T3 has, else the row as it is"""
    if row[4].isdigit():
        shown = t3_link.at_pane(row[4])
        return live(shown['thread']) if shown else row
    if known := t3_link.known(row[0]):
        return live(known['thread'])
    try:
        return named(row[0])
    except ValueError:
        return row


def caller(sid):
    row = live(os.environ['T3CODE_THREAD_ID'])
    check(row[0] == sid, 'this shell is not the T3 thread\'s own session')
    return row


def proof(row, mode):
    """codex_fleet.verify for a thread: who it is and what it is doing, asked again"""
    from t3_safety import Refused, check as may_send
    now, sid = live(row.thread), row[0]
    check(now[0] == sid, 'the thread has moved to another session')
    check(not (CC/'fleet/hold'/sid).exists(), 'session on hold')
    check(mode == 'source' or not (TRANSFERS/sid).exists(), f'{now[1]} has handed over')
    check(now[2] in ALLOWED[mode], f'{now[1]} is {now[2]}')
    if mode == 'to':
        try:
            may_send(sid, now.state.driver(), now.state.last_status(), now.state.ran())
        except Refused as error:
            raise ValueError(f'{now[1]}: {error}') from None
    return now


def has(row, token):
    """Whether T3 took the assignment: sent under that id, or launched with it in the text"""
    def question(t3):
        said = t3.whole(row.thread).messages
        return token in said or any(token in (m.get('text') or '') for m in said.values()
                                    if m.get('role') == 'user')
    return ask(question)


def give(row, text, token):
    """T3 takes a message id once, so the same token may be sent again after a lost answer"""
    from t3_safety import Refused
    try:
        ask(lambda t3: t3_link.deliver(row.thread, row[0], text, mid=token, idle=True, t3=t3))
    except Refused as error:
        raise ValueError(str(error)) from None


def reply(row, state):
    full = ask(lambda t3: t3.whole(row.thread))
    run = next((r for r in reversed(full.ordered())
                if r['status'] not in ('queued', 'rolled_back')), {})
    said = [i for i in full.items() if i['type'] == 'assistant_message' and i.get('text')
            and i.get('runId') == run.get('id')]
    text = ' '.join(clean(said[-1]['text'], raw=True).split()) if said else ''
    if run.get('status') != 'completed':
        check(state != 'done', f"its turn did not finish: {run.get('status')}")
        return f"T3 turn {run.get('status')}. {text}".strip()
    check(text, 'its turn ended without a reply, require explicit worker report')
    return text


def turns(row):
    """Goes up with each turn that starts"""
    return max((r['ordinal'] for r in row.state.runs.values() if r['status'] != 'queued'),
               default=0)


def stopped(thread):
    """T3 has put the thread away, and nothing of it still runs"""
    try:
        live(thread)
        return False
    except Gone:
        pass

    from t3_client import T3Error

    def question(t3):
        try:
            return not t3.thread(thread).active()
        except T3Error:
            # Deleted: there is nothing left to ask about. A lost connection is no such answer
            if not t3.client.link_up.is_set():
                raise
            return True
    return ask(question)


def titles(sure=False):
    """(thread, name, folder) of all T3 has open, none when it does not run: neither do its
    agents then. `sure` refuses while its record is there and it does not answer"""
    try:
        return ask(lambda t3: [(t['id'], fold(t3_link.named(t)), folder(t3, t))
                               for t in t3.shell.rows()])
    except Away:
        base = Path(os.getenv('T3CODE_HOME') or Path.home()/'.t3')
        if sure and (base/'userdata/server-runtime.json').exists():
            raise
        return []
