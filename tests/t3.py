"""cc-t3 against a planted T3 database and a fake t3. Run with python3 -B tests/t3.py."""
import json
import os
import socket
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
P = 'orchestration_v2_projection'
SCHEMA = f'''
create table {P}_threads (thread_id, project_id, title, active_provider_thread_id, updated_at,
    archived_at, deleted_at, payload_json, provider_instance_id);
create table {P}_provider_threads (provider_thread_id, thread_id, driver, payload_json);
create table {P}_runs (run_id, thread_id, ordinal, status, completed_at, provider_thread_id,
    provider_instance_id, payload_json);
create table {P}_runtime_requests (thread_id, status);
create table {P}_provider_session_bindings (provider_session_id, thread_id);
create table {P}_turn_items (run_id, thread_id, ordinal, type, status, payload_json);
create table projection_projects (project_id, workspace_root, deleted_at);
'''
FAKE_T3 = '''#!/bin/bash
printf '%s\\n' "$@" >"$HOME/t3.args"
[[ " $* " == *" - "* ]] && cat >"$HOME/t3.stdin"
[[ -f $HOME/t3.err ]] && cat "$HOME/t3.err" >&2
cat "$HOME/t3.out"
exit "$(cat "$HOME/t3.rc")"
'''
FAKE_SPAWN = '''#!/bin/bash
printf '%s\\n' "$@" >"$HOME/spawn.args"
[[ -f $HOME/spawn.fail ]] && { echo "cc-spawn: no" >&2; exit 1; }
[[ -f $HOME/registry.next ]] && cp "$HOME/registry.next" "$HOME/.claude/sessions/9.json"
echo 77
'''


def iso(age):
    at = datetime.fromtimestamp(time.time() - age, timezone.utc)
    return at.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def sid(n):
    return f'{n:08d}-0000-4000-8000-000000000000'


class T3(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = h = Path(tmp.name).resolve()
        self.data = h/'t3/userdata'
        self.bin = h/'.claude/bin'
        self.registry = h/'.claude/sessions'
        self.context = h/'.claude/cache/context'
        self.repo = h/'repo'
        for d in (self.data, self.bin, self.registry, self.context, self.repo):
            d.mkdir(parents=True)
        for name in ('cc-t3', 'cc-account'):
            (self.bin/name).symlink_to(REPO/'bin'/name)
        # Linux may have sqlite3 in ~/bin, outside the isolated HOME.
        if shutil.which('sqlite3'):
            (self.bin/'sqlite3').symlink_to(Path(shutil.which('sqlite3')).resolve())
        self.script('t3', FAKE_T3)
        self.script('cc-spawn', FAKE_SPAWN)
        self.script('wzcli', '#!/bin/bash\necho "[]"\n')
        self.t3_says('')
        (h/'.claude/settings.json').write_text('{"model": "opus"}')
        (h/'.claude/accounts').write_text(
            f'work ~/.claude w@example.invalid *\nhome ~/.claude-home h@example.invalid {h}/own\n')
        self.settings(claudeAgent={}, mine={'config': {'homePath': '~/.claude-home/'}})
        self.server = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(self.server.close)
        port = self.server.getsockname()[1]
        (self.data/'server-runtime.json').write_text(json.dumps(
            {'pid': 1, 'origin': f'http://127.0.0.1:{port}'}))
        self.db = sqlite3.connect(self.data/'statev2.sqlite')
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute('insert into projection_projects values (?, ?, null)', ('p', str(self.repo)))
        self.db.commit()

    def script(self, name, text):
        path = self.bin/name
        path.unlink(missing_ok=True)
        path.write_text(text)
        path.chmod(0o755)

    def settings(self, **providers):
        (self.data/'settings.json').write_text(json.dumps({'providerInstances': {
            k: {'driver': 'claudeAgent', **v} for k, v in providers.items()}}))

    def t3_says(self, out, rc=0, err=''):
        out = json.dumps(out) if isinstance(out, dict) else out
        (self.home/'t3.out').write_text(out)
        (self.home/'t3.rc').write_text(str(rc))
        (self.home/'t3.err').write_text(err)

    def thread(self, n, title, *runs, age=60, native='', instance='claudeAgent', driver='claudeAgent',
               tasks=(), **extra):
        native = sid(n) if native == '' else native
        lineage = {'relationshipToParent': extra.pop('relation', None)}
        self.db.execute(f'insert into {P}_threads values (?,?,?,?,?,?,?,?,?)', (
            f'mcp:{n}', 'p', title, f'pt{n}', iso(age), extra.pop('archived', None), None,
            json.dumps({'worktreePath': extra.pop('worktree', None), 'lineage': lineage}), instance))
        self.db.execute(f'insert into {P}_provider_threads values (?,?,?,?)', (
            f'pt{n}', f'mcp:{n}', driver, json.dumps({
                'nativeThreadRef': {'nativeId': native} if native else None,
                'pendingBackgroundTasks': list(tasks)})))
        for i, status in enumerate(runs or ['completed']):
            done = None if status in ('running', 'queued') else iso(age)
            self.run_row(n, i, f'pt{n}', instance, status, done)
        self.db.commit()
        self.assertFalse(extra)

    def run_row(self, n, i, provider, instance, status, done):
        begun = None if status == 'queued' else done or iso(5)
        self.db.execute(f'insert into {P}_runs values (?,?,?,?,?,?,?,?)', (
            f'run{n}.{i}', f'mcp:{n}', i, status, done, provider, instance,
            json.dumps(dict(startedAt=begun))))

    def moved(self, n, to, age, native, driver='claudeAgent'):
        """A thread that ran on another account, that long ago, and is to go on there"""
        self.db.execute(f'insert into {P}_provider_threads values (?,?,?,?)', (
            f'pt{n}-{to}', f'mcp:{n}', driver,
            json.dumps({'nativeThreadRef': {'nativeId': native}})))
        self.run_row(n, -1, f'pt{n}-{to}', to, 'completed', iso(age))
        self.db.execute(f'update {P}_threads set provider_instance_id = ? where thread_id = ?',
                        (to, f'mcp:{n}'))
        self.db.commit()

    def request(self, n, question):
        self.db.execute(f"insert into {P}_runtime_requests values (?, 'pending')", (f'mcp:{n}',))
        self.item(n, 'user_input_request', 'waiting', questions=[
            {'question': question, 'options': [{'label': 'Red'}, {'label': 'Blue'}]}])

    def item(self, n, kind, status, **payload):
        self.db.execute(f'insert into {P}_turn_items values (?,?,1,?,?,?)',
                        (f'run{n}.0', f'mcp:{n}', kind, status, json.dumps(payload)))
        self.db.commit()

    def register(self, n, entrypoint, pid=None):
        pid = pid or os.getpid()
        (self.registry/f'{pid}.json').write_text(json.dumps(
            {'pid': pid, 'sessionId': sid(n), 'entrypoint': entrypoint, 'name': 'x'}))

    def run_t3(self, *args, rc=0, stdin='', cwd=None, **env):
        r = subprocess.run([self.bin/'cc-t3', *args], input=stdin, text=True, capture_output=True,
                           cwd=cwd or self.repo, timeout=30, env={
                               'HOME': str(self.home), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
                               'T3CODE_HOME': str(self.home/'t3'), 'LANG': 'en_GB.UTF-8', **env})
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        if rc:
            self.assertEqual(r.stderr.count('\n'), 1, r.stderr)
        return r.stderr if rc else r.stdout

    def sent(self, name='t3'):
        path = self.home/f'{name}.args'
        return path.read_text().split('\n')[:-1] if path.exists() else None

    def rows(self):
        return [line.split('\t') for line in self.run_t3('list').splitlines()]

    # list

    def test_list_rows_and_states(self):
        self.thread(1, ' Fix  the\tparser ', age=10)
        self.thread(2, 'busy', 'completed', 'running', age=20)
        self.thread(3, 'asks', 'running', age=30)
        self.request(3, 'Which?')
        self.thread(4, 'failed', 'completed', 'failed', age=40)
        self.thread(5, 'recovered', 'failed', 'completed', age=50)
        self.thread(6, 'parked', tasks=[{'taskId': 'a'}], age=60)
        self.thread(7, 'new status', 'hatching', age=70)
        for n, origin, status in ((8, 'provider_native', 'running'),
                                  (9, 'provider_native', 'completed'), (10, 'app_owned', 'running'),
                                  (11, 'provider_native', 'running')):
            self.thread(n, f'subagent {n}', age=n * 10)
            self.item(n, 'subagent', status, origin=origin)
            if n < 11:  # archived since, 11 has let go of its session
                self.db.execute(f'insert into {P}_provider_session_bindings values (?,?)',
                                ('s', f'mcp:{n}'))
        self.db.commit()
        rows = self.rows()
        self.assertEqual([r[3] for r in rows],
                         ['idle', 'busy', 'asking', 'errored', 'idle', 'busy', 'busy', 'busy', 'idle',
                          'idle', 'idle'])
        self.assertEqual(rows[0][:6], ['mcp:1', sid(1), 'fix-the-parser', 'idle', 'work', str(self.repo)])
        self.assertAlmostEqual(int(rows[0][6]), time.time() - 10, delta=3)

    def test_list_absent_fields_and_accounts(self):
        self.thread(1, '', 'running', native=None, age=1)
        self.thread(2, 'mine', instance='mine', worktree='/w/t', age=2)
        self.thread(3, 'gone', instance='deleted', age=3)
        self.thread(4, 'cx', driver='codex', instance='codex', age=4)
        rows = self.rows()
        self.assertEqual(rows[0][1:5], ['-', '-', 'busy', 'work'])
        self.assertEqual((rows[1][4], rows[1][5]), ('home', '/w/t'))
        self.assertEqual([rows[2][4], rows[3][4]], ['-', 'codex'])
        first = json.loads(self.run_t3('list', '--json'))[0]
        self.assertEqual(list(first), ['thread', 'sid', 'name', 'state', 'account', 'cwd', 'updated_epoch',
                                       'waiting'])
        self.assertIsNone(first['sid'])

    def test_list_leaves_out_archived_and_subagents(self):
        self.thread(1, 'old', archived=iso(5))
        self.thread(2, 'child', relation='subagent')
        self.assertEqual(self.run_t3('list'), '')

    # nothing to talk to

    def test_no_server(self):
        self.server.close()
        for args in (['list'], ['of', 'x'], ['send', 'x', 'y'], ['open', 'x'], ['start', 'x']):
            self.assertIn('not running', self.run_t3(*args, rc=6))
        (self.data/'server-runtime.json').unlink()
        self.assertIn('not running', self.run_t3('list', rc=6))

    def test_no_app(self):
        (self.bin/'t3').unlink()
        self.assertIn('not installed', self.run_t3('list', rc=6))

    def test_schema_change(self):
        self.thread(1, 'a')
        self.db.execute(f'alter table {P}_threads rename column title to heading')
        self.assertIn('t3_db', self.run_t3('list', rc=1))

    def test_session_id_moved(self):
        self.thread(1, 'a', native=None)
        self.assertIn('t3_db', self.run_t3('list', rc=1))

    # which thread

    def test_of(self):
        self.thread(1, 'One Two')
        for target in ('mcp:1', sid(1), 'one-two', ' ONE  two '):
            self.assertEqual(self.run_t3('of', target), f'mcp:1\t{sid(1)}\n')
        self.assertIn('no T3 thread', self.run_t3('of', 'three', rc=1))

    def test_ambiguous_name(self):
        self.thread(1, 'same')
        self.thread(2, 'Same')
        err = self.run_t3('of', 'same', rc=1)
        self.assertIn('mcp:1', err)
        self.assertIn('mcp:2', err)

    # start

    def test_start_refuses_before_it_asks_t3(self):
        self.assertIn('one prompt', self.run_t3('start', 'two', 'words', rc=1))
        self.assertIn('unknown option', self.run_t3('start', '--nope', 'x', rc=1))
        self.assertIn('empty one', self.run_t3('start', '-', rc=1))
        self.assertIn('no account', self.run_t3('start', '--account', 'nobody', 'x', rc=1))
        self.assertIn('no such directory', self.run_t3('start', '--cwd', '/none', 'x', rc=1))

    # send

    def test_send(self):
        self.thread(1, 'a')
        self.t3_says('Sent.\n')
        self.assertEqual(self.run_t3('send', 'a', '--', '--odd text'), 'Sent.\n')
        self.assertEqual(self.sent(), ['thread', 'send', 'mcp:1', '-'])
        self.assertEqual((self.home/'t3.stdin').read_text(), '--odd text')

    def test_a_send_to_a_busy_thread_says_what_waits_before_it(self):
        """The planted queue has the message sent in it"""
        self.t3_says('Queued.\n')
        env = {'HOME': str(self.home), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'LANG': 'en_GB.UTF-8',
               'T3CODE_HOME': str(self.home/'t3')}
        for n, (runs, words) in enumerate((
                (('running', 'queued'), 'after the running turn. wz send a1 '),
                (('running', 'queued', 'queued', 'queued'), 'turn and 2 that waited before it'),
                (('running',), ''), (('completed',), '')), 1):
            self.thread(n, f'a{n}', *runs)
            r = subprocess.run([self.bin/'cc-t3', 'send', f'a{n}', 'x'], env=env, text=True,
                               capture_output=True, timeout=30)
            self.assertEqual((r.returncode, r.stdout), (0, 'Queued.\n'))
            self.assertIn(words, r.stderr)
            self.assertEqual(r.stderr.count('\n'), bool(words))
        self.assertEqual([r[7] for r in sorted(self.rows())], ['1', '3', '0', '0'])

    def test_send_refuses_a_held_session(self):
        self.thread(1, 'a')
        self.register(1, 'cli')
        self.assertIn('open in', self.run_t3('send', 'a', 'x', rc=3))
        self.assertIn('open in', self.run_t3('send', 'a', 'x', '--force', rc=3))
        self.assertIsNone(self.sent())

    def test_send_refuses_a_codex_in_a_terminal(self):
        self.thread(1, 'cx', driver='codex', instance='codex')
        live = self.home/'.codex/fleet/live'
        live.mkdir(parents=True)
        (live/'5.json').write_text(json.dumps({'pid': os.getpid(), 'sessionId': sid(1)}))
        self.assertIn('open in', self.run_t3('send', 'cx', 'x', '--force', rc=3))
        self.assertIsNone(self.sent())
        # One without our hooks is only a command line
        (live/'5.json').unlink()
        self.t3_says('Sent.\n')
        self.script('ps', f'#!/bin/bash\n[[ $1 == -axo ]] && echo "4242 pts/3 codex resume {sid(1)}"\n')
        self.run_t3('send', 'cx', 'x', rc=3)
        self.script('ps', '#!/bin/bash\necho "4242 pts/3 codex app-server"\n')
        self.run_t3('send', 'cx', 'x')

    def test_send_stops_when_the_check_itself_fails(self):
        self.thread(1, 'a')
        self.script('python3', '#!/bin/bash\nexit 1\n')
        self.assertIn('cannot tell', self.run_t3('send', 'a', 'x', rc=1))
        self.assertIsNone(self.sent())

    def test_a_half_written_registry_file_hides_nobody(self):
        self.thread(1, 'a')
        self.register(1, 'cli')
        (self.registry/'1.json').write_text('{"pid": 1, "sess')
        self.run_t3('send', 'a', 'x', rc=3)

    def test_t3s_own_process_and_dead_ones_do_not_hold(self):
        self.thread(1, 'a')
        self.register(1, 't3-code')
        self.register(1, 'cli', pid=99999999)
        self.t3_says('Sent.\n')
        self.run_t3('send', 'a', 'x')

    def test_unregistered_resume_holds(self):
        self.thread(1, 'a')
        self.t3_says('Sent.\n')
        line = f'claude --dangerously-skip-permissions --resume {sid(1)}'
        self.script('ps', f'#!/bin/bash\n[[ $1 == -axo ]] && echo "4242 ttys001 {line}"\nexit 0\n')
        self.run_t3('send', 'a', 'x', rc=3)
        # its registry file says it has moved on (/clear)
        (self.registry/'4242.json').write_text(json.dumps({'pid': 4242, 'sessionId': sid(2)}))
        self.run_t3('send', 'a', 'x')
        (self.registry/'4242.json').unlink()
        self.script('ps', f'#!/bin/bash\necho "4242 ?? {line} --output-format stream-json"\n')
        self.run_t3('send', 'a', 'x')

    def test_cold(self):
        self.thread(1, 'a', age=3700)
        self.t3_says('Sent.\n')
        self.assertIn('cold', self.run_t3('send', 'a', 'x', rc=5))
        self.run_t3('send', 'a', 'x', '--force')
        self.assertIn('cold', self.run_t3('open', 'a', rc=5))
        # a terminal talked to it since
        (self.context/sid(1)).write_text(f'3\t200000\t1\t{int(time.time()) + 600}\t3600\t-\n')
        self.run_t3('send', 'a', 'x')

    def test_back_on_an_account_where_its_session_is_cold(self):
        for n, (age, back, rc) in enumerate(((60, 3700, 5), (60, 60, 0), (3700, 60, 0)), 1):
            self.thread(n, f'a{n}', age=age)
            self.moved(n, 'claudeAgent_work', back, sid(90 + n))
            self.t3_says('Sent.\n')
            self.assertEqual('cold' in self.run_t3('send', f'a{n}', 'x', rc=rc), bool(rc), n)
            self.run_t3('send', f'a{n}', 'x', '--force')
            self.assertIn(sid(n), self.run_t3('list'), 'the one that has had the last turn')
        self.assertNotIn('next', self.run_t3('list', '--json'))
        (self.home/'.claude/fleet/hold').mkdir(parents=True)
        for held in (sid(2), sid(92)):
            (self.home/'.claude/fleet/hold'/held).touch()
            self.assertIn('on hold', self.run_t3('send', 'a2', 'x', rc=1))
            (self.home/'.claude/fleet/hold'/held).unlink()

    def test_going_back_makes_no_cold_thread_warm(self):
        """T3 gives the turns that go the time of that"""
        self.t3_says('Sent.\n')
        for n, rolled in enumerate(((1,), (0, 1)), 1):
            self.thread(n, f'a{n}', 'completed', 'completed', age=3700)
            for i in rolled:
                self.db.execute(f"update {P}_runs set status = 'rolled_back', completed_at = ? "
                                'where run_id = ?', (iso(5), f'run{n}.{i}'))
            self.db.commit()
        self.assertIn('cold', self.run_t3('send', 'a1', 'x', rc=5))
        self.run_t3('send', 'a2', 'x')  # nothing left to be read again

    def test_a_fresh_fork_is_as_cold_as_its_source(self):
        self.t3_says('Sent.\n')
        for n, (age, driver, rc) in enumerate(((3700, 'claudeAgent', 5), (60, 'claudeAgent', 0),
                                               (3700, 'codex', 0)), 1):
            self.thread(n, f'a{n}', age=age, driver=driver, instance=driver)
            self.db.execute(f'insert into {P}_threads values (?,?,?,?,?,?,?,?,?)', (
                f'mcp:f{n}', 'p', f'fork{n}', None, iso(1), None, None,
                json.dumps({'forkedFrom': {'type': 'run', 'runId': f'run{n}.0'}}), driver))
            self.db.commit()
            self.assertEqual('cold' in self.run_t3('send', f'fork{n}', 'x', rc=rc), bool(rc), n)
            self.run_t3('send', f'fork{n}', 'x', '--force')
        self.assertIn(['mcp:f1', '-', 'fork1', 'idle'], [r[:4] for r in self.rows()])

    def test_an_old_codex_session_is_not_cold(self):
        self.t3_says('Sent.\n')
        self.thread(1, 'a', driver='codex', instance='codex', age=9000)
        self.run_t3('send', 'a', 'x')
        self.thread(2, 'b')
        self.moved(2, 'codex', 9000, sid(92), driver='codex')
        self.run_t3('send', 'b', 'x')

    def test_a_stale_terminal_record_does_not_make_it_cold(self):
        self.thread(1, 'a')
        (self.context/sid(1)).write_text(f'3\t200000\t1\t{int(time.time()) - 600}\t3600\t-\n')
        self.t3_says('Sent.\n')
        self.run_t3('send', 'a', 'x')

    def test_an_old_question_is_not_cold(self):
        self.thread(1, 'a', 'completed', 'running', age=9000)
        self.request(1, 'Which?')
        self.t3_says('Answered.\n')
        self.assertEqual(self.run_t3('send', 'a', 'Red'), 'Answered.\n')

    def wait(self, rc=0, **says):
        self.t3_says({'threadId': 'mcp:1', 'runId': 'run1.0', 'reply': None, 'error': None, **says},
                     rc=0 if says['status'] == 'completed' else 1)
        return self.run_t3('send', 'a', 'x', '--wait', rc=rc)

    def test_wait(self):
        self.thread(1, 'a')
        self.assertEqual(self.wait(status='completed', reply='two\nlines'), 'two\nlines\n')
        self.assertEqual(self.sent()[-2:], ['--wait', '--json'])
        self.assertIn('without a word', self.wait(rc=1, status='completed'))
        self.assertIn('failed: killed', self.wait(rc=1, status='failed', error='killed'))
        self.item(1, 'system_notice', 'completed',
                  message='blocked by hook:\n[guard]: open in pane 5\n\n\nOriginal prompt: x\n\ny')
        err = self.wait(rc=1, status='completed')
        self.assertIn('blocked by hook: [guard]: open in pane 5', err)
        self.assertNotIn('Original prompt', err)

    def test_wait_ends_on_a_question(self):
        self.thread(1, 'a', 'running')
        self.request(1, 'Which?')
        self.assertIn('Which? (Red | Blue)', self.wait(rc=1, status='waiting'))

    def test_wait_when_t3_fails(self):
        self.thread(1, 'a')
        self.t3_says('', rc=1, err='noise\nThe thread is locked.\n')
        self.assertIn('The thread is locked.', self.run_t3('send', 'a', 'x', '--wait', rc=1))

    def chat_fixture(self):
        self.thread(1, 'My Thread')
        self.script('t3', f'''#!{sys.executable}
import json, os, pathlib, sys
h = pathlib.Path(os.environ['HOME'])
p = h / 'server.json'
messages = json.loads(p.read_text()) if p.exists() else []
assert sys.argv[1] == 'thread' and sys.argv[3] == 'mcp:1'
if sys.argv[2] == 'show':
    print(json.dumps(dict(messages=messages)))
else:
    assert sys.argv[2:] == ['send','mcp:1','-','--wait','--json']
    text = sys.stdin.read()
    messages.extend([dict(role='user', text=text), dict(role='assistant', text='Echo '+text)])
    p.write_text(json.dumps(messages))
    if text == 'disconnect':
        sys.exit(1)
    print(json.dumps(dict(status="completed", reply="Echo "+text)))
''')
        return self.home/'server.json'

    def test_chat_keeps_both_sides_in_t3(self):
        p = self.chat_fixture()
        body = '--force $(exit 1)\nsecond line'
        out = self.run_t3('chat', sid(1), stdin=f'Hey\n/multi\n{body}\n/send\n/quit\n')
        self.assertIn('Claude> Echo Hey', out)
        self.assertEqual([m['text'] for m in json.loads(p.read_text())],
                         ['Hey', 'Echo Hey', body, 'Echo '+body])
        out = self.run_t3('chat', 'my-thread', stdin='/history\n/quit\n')
        self.assertIn('You> Hey\nClaude> Echo Hey', out)
        self.assertEqual(len(json.loads(p.read_text())), 4)

    def test_chat_never_replays_uncertain_sends_or_partial_blocks(self):
        p = self.chat_fixture()
        out = self.run_t3('chat', sid(1), stdin='disconnect\n/history\n/multi\nunfinished')
        self.assertIn('You> disconnect', out)
        self.assertEqual(len(json.loads(p.read_text())), 2)

    def test_chat_never_overlaps_a_native_writer(self):
        p = self.chat_fixture()
        self.register(1, 'cli')
        self.run_t3('chat', sid(1), stdin='Hey\n', rc=3)
        self.assertFalse(p.exists())

    def test_chat_stops_on_invalid_history(self):
        self.thread(1, 'a')
        self.script('t3', '#!/bin/bash\necho "$2" >> "$HOME/calls"\necho bad-json\n')
        self.assertIn('history', self.run_t3('chat', 'a', stdin='Hey\n', rc=1))
        self.assertEqual((self.home/'calls').read_text(), 'show\n')

    def test_chat_respects_holds_and_control_characters(self):
        p = self.chat_fixture()
        p.write_text(json.dumps([dict(role='assistant', text='hi\x1b]2;title\x07')]))
        out = self.run_t3('chat', sid(1), stdin='/quit\n')
        self.assertNotIn('\x1b', out)
        self.assertNotIn('\x07', out)
        hold = self.home/'.claude/fleet/hold'/sid(1)
        hold.parent.mkdir(parents=True)
        hold.touch()
        self.run_t3('chat', sid(1), '--force', stdin='Hey\n', rc=1)
        self.assertEqual(len(json.loads(p.read_text())), 1)

    # open

    def test_open_defaults_to_native(self):
        self.real_spawn(age=60)
        self.assertEqual(self.run_t3('open', 'a', '--workspace', 'w'), '77\n')
        cmd = (self.home/'wz.args').read_text()
        self.assertIn('claude --', cmd)
        self.assertIn('--resume ' + sid(1), cmd)
        self.assertNotIn('cc-t3 chat', cmd)

    def test_open_synced(self):
        self.real_spawn(age=60)
        self.assertEqual(self.run_t3('open', 'a', '--synced', '--workspace', 'w'), '77\n')
        cmd = (self.home/'wz.args').read_text()
        self.assertIn('cc-t3-ui mcp:1', cmd)
        self.assertNotIn('claude --', cmd)
        self.assertNotIn('--resume', cmd)

    def test_open_synced_any_provider_cold_or_busy(self):
        self.thread(1, 'Codex one', driver='codex', age=9000)
        self.thread(2, 'Busy', 'running')
        for name, thread in (('codex-one', 'mcp:1'), ('busy', 'mcp:2')):
            self.run_t3('open', name, '--synced', '--tab')
            self.assertEqual(self.sent('spawn'), ['--t3-ui', thread, '--cwd', str(self.repo), '--tab'])

    def test_open_native(self):
        self.thread(1, 'My Thread', instance='mine', worktree=str(self.repo))
        (self.home/'registry.next').write_text(json.dumps(
            {'pid': os.getpid(), 'sessionId': sid(1), 'entrypoint': 'cli'}))
        self.assertEqual(self.run_t3('open', 'my-thread', '--native', '--workspace', 'w', '--tab'), '77\n')
        self.assertEqual(self.sent('spawn'), [
            '--resume', sid(1), '--cache-checked', '--cwd', str(self.repo), '--workspace', 'w', '--tab',
            '--account', 'home', '--name', 'my-thread'])
        self.run_t3('open', 'my-thread', rc=3)

    def test_open_mid_turn(self):
        self.thread(1, 'a', 'running')
        self.thread(2, 'b', 'running')
        self.request(2, 'Which?')
        self.run_t3('open', 'a', '--force', rc=4)
        self.assertIn('answer', self.run_t3('open', 'b', rc=4))
        self.assertIsNone(self.sent('spawn'))

    def test_open_refusals(self):
        self.thread(1, 'a')
        self.thread(2, 'cx', driver='codex', instance='codex')
        self.thread(3, 'lost', instance='deleted')
        self.assertIn('--model', self.run_t3('open', 'a', '--model', 'opus', rc=1))
        self.assertIn('codex', self.run_t3('open', 'cx', rc=1))
        self.assertIn('no account', self.run_t3('open', 'lost', rc=1))
        (self.home/'spawn.fail').touch()
        self.assertIn('cc-spawn', self.run_t3('open', 'a', rc=1))

    # the cold check, through the real cc-spawn and native()

    def real_spawn(self, age):
        self.thread(1, 'a', age=age)
        (self.bin/'cc-spawn').unlink()
        (self.bin/'cc-spawn').symlink_to(REPO/'bin/cc-spawn')
        self.script('cc-codex', f'''#!/bin/bash
echo "$@" >>"$HOME/codex.args"
exec "{sys.executable}" -B "{REPO}/bin/cc-codex" "$@"
''')
        registry = json.dumps({'pid': os.getpid(), 'sessionId': sid(1), 'entrypoint': 'cli'})
        self.script('wzcli', f'''#!/bin/bash
[[ $1 == list ]] && echo "[]" && exit
echo "$@" >>"$HOME/wz.args"
echo '{registry}' >"$HOME/.claude/sessions/9.json"
echo 77
''')
        (self.home/'.claude/projects/p').mkdir(parents=True)
        (self.home/f'.claude/projects/p/{sid(1)}.jsonl').touch()
        (self.context/sid(1)).write_text(f'3\t200000\t1\t{int(time.time()) - 600}\t3600\t-\n')

    def spawned(self):
        return (self.home/'wz.args').exists()

    def native_calls(self):
        return [line for line in (self.home/'codex.args').read_text().splitlines()
                if line.startswith('native ')]

    def tool(self, name, *args):
        return subprocess.run([self.bin/name, *args], text=True, capture_output=True, cwd=self.repo,
                              timeout=30, env={'HOME': str(self.home), 'LANG': 'en_GB.UTF-8',
                                               'PATH': '/usr/bin:/bin:/usr/sbin:/sbin'})

    def test_expired_record_with_a_recent_t3_turn_opens(self):
        self.real_spawn(age=60)
        self.assertEqual(self.run_t3('open', 'a', '--workspace', 'w'), '77\n')
        self.assertEqual(self.native_calls(), [f'native claude {sid(1)} resume cache-checked']*2)

    def test_really_cold_opens_only_by_force(self):
        self.real_spawn(age=3700)
        self.run_t3('open', 'a', '--workspace', 'w', rc=5)
        self.assertFalse(self.spawned())
        self.assertEqual(self.run_t3('open', 'a', '--workspace', 'w', '--force'), '77\n')

    def test_held_session_is_refused_with_the_flag(self):
        self.real_spawn(age=60)
        hold = self.home/'.claude/fleet/hold'/sid(1)
        hold.parent.mkdir(parents=True)
        hold.touch()
        self.assertIn('on hold', self.run_t3('open', 'a', '--workspace', 'w', '--force', rc=1))
        self.assertFalse(self.spawned())

    def test_the_flag_in_cc_spawn(self):
        self.real_spawn(age=60)
        resume = ('--resume', sid(1), '--account', 'work', '--workspace', 'w')
        r = self.tool('cc-spawn', *resume)
        self.assertIn('cold Claude thread', r.stderr)
        self.assertEqual(self.native_calls(), [f'native claude {sid(1)} resume'])
        for args in (('--name', 'n', 'prompt'), ('--fork', sid(1)), ('--codex', '--resume', sid(1))):
            r = self.tool('cc-spawn', '--cache-checked', *args)
            self.assertEqual((r.returncode, r.stderr),
                             (1, 'cc-spawn: --cache-checked needs a Claude --resume\n'))
        self.assertFalse(self.spawned())

    def test_native_skips_only_the_cold_check(self):
        self.real_spawn(age=60)
        native = lambda *a: self.tool('cc-codex', 'native', *a)
        flag = 'cache-checked'
        self.assertIn('cold', native('claude', sid(1), 'resume').stderr)
        self.assertEqual(native('claude', sid(1), 'resume', flag).returncode, 0)
        self.assertIn('invalid cache', native('claude', sid(1), 'resume', 'yes').stderr)
        self.assertIn('invalid id', native('claude', 'x', 'resume', flag).stderr)
        self.assertIn('no matching Codex', native('codex', sid(1), 'resume', flag).stderr)
        fleet = self.home/'.codex/fleet'
        for path, why in ((fleet/'transfers'/sid(1), 'already transferred'),
                          (fleet/'records'/f'{sid(1)}.json', 'ambiguous provider')):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{"cwd": "/", "status": "ended"}')
            self.assertIn(why, native('claude', sid(1), 'resume', flag).stderr)
            path.unlink()

    def test_offline_spares_only_t3s_own_process(self):
        code = '''
import sys
sys.path.insert(0, sys.argv[1])
import codex_fleet as f
f.sandbox = lambda: False
f.data = lambda p: {}
for entry in ('t3-code', 'cli'):
    f.registrations = lambda *a, **k: iter([dict(sessionId='s', entrypoint=entry)])
    for spare in (False, True):
        try: f.offline('s', spare); print(entry, spare, 'ok')
        except Exception as e: print(entry, spare, e)
'''
        r = subprocess.run(['python3', '-c', code, REPO/'fleet'], capture_output=True, text=True)
        self.assertEqual(r.stdout.split('\n')[:4], [
            't3-code False source still registered', 't3-code True ok',
            'cli False source still registered', 'cli True source still registered'], r.stderr)


if __name__ == '__main__':
    unittest.main()
