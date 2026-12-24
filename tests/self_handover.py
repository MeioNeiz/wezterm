"""Claude leader succession with a scratch HOME, disposable PTYs and fake mux."""
import base64
import fcntl
import json
import os
import pty
import random
import shlex
import subprocess
import time
import unittest
import uuid

import fleet

REPO, put = fleet.REPO, fleet.put


def read(path):
    return json.loads(path.read_text())


class SelfHandover(unittest.TestCase):
    def setUp(self):
        self.f = f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.source = dict(sid=f.claude, pane=12, claude=True)
        self.env = dict(CLAUDE_CODE_SESSION_ID=f.claude, WEZTERM_PANE='12')
        self.registry = next((f.cc/'sessions').glob('*.json'))
        self.transfer = f.root/'transfers'/f.claude
        self.ticket = f.root/'claude-stop'/f.claude
        self.ledger = f.home/'docs/notes/.fleet-coordinator.json'
        f.coord('takeover', '--vacant', '--goal', 'finish tests', **self.source)
        # Trap the legacy rename and spawn before it can start a close timer.
        for name, body in [('ccx', 'echo rename >>"$HOME/actions"; exit 1'),
                           ('cc-spawn', '[[ " $* " == *" --transfer-id "* || '
                            '" $* " == *" --dry-run "* ]] || exit 5\n'
                            f'exec {REPO}/bin/cc-spawn "$@"')]:
            path = f.bin/name
            path.unlink()
            put(path, '#!/bin/bash\n' + body + '\n')
            path.chmod(0o755)

    def launch(self, *args):
        # A disposable foreground process with the exact native argv layout.
        # A script would put the interpreter and script name before the flags.
        f = self.f
        exe = f.home/'claude'
        if not exe.exists():
            subprocess.run(['cc', '-x', 'c', '-', '-o', exe], check=True, text=True,
                           cwd=f.home, env=f.env, input='#include <stdio.h>\n'
                           'int main(void){puts("ready"); fflush(stdout); getchar();}')
        pid, fd = pty.fork()
        if not pid:
            os.chdir(f.home)
            os.execve(exe, ['claude', *args], f.env)

        def close():
            os.write(fd, b'\n')
            os.waitpid(pid, 0)
            os.close(fd)

        self.addCleanup(close)
        self.assertIn(b'ready', os.read(fd, 128))
        old = read(self.registry)
        self.registry.unlink()
        self.registry = f.cc/'sessions'/f'{pid}.json'
        put(self.registry, dict(old, pid=pid))

    def test_launch_flags(self):
        f = self.f
        self.launch('--permission-mode', 'default', '--model=claude-opus-5-6',
                    '--effort=medium', '--name', 'green', '--session-id', f.claude,
                    '--', '--effort', 'max', '--model', 'codex', 'private text')
        args = ('cc-handover', 'green', '--new', '--tab')
        preview = f.cmd(*args, '--dry-run')
        self.assertIn('--effort medium', preview)
        self.assertIn('--model claude-opus-5-6', preview)
        self.assertNotIn('private text', preview)
        other = f.cmd(*args, '--codex', '--dry-run')
        self.assertNotIn('claude-opus-5-6', other)
        self.assertNotIn('medium', other)
        self.assertFalse(f.log())
        self.assertFalse(self.transfer.exists())
        f.cmd(*args)
        self.assertIn('--effort medium', f.log())
        self.assertIn('--model claude-opus-5-6', f.log())
        self.assertNotIn('private text', f.log())

    def test_missing_launch_flags(self):
        f = self.f
        for args, model, effort in [
                (('--name', 'green', '--', '--effort', 'high'), False, False),
                (('prompt', '--model', 'opus'), False, False),
                (('--effort', 'medium'), False, True),
                (('--model', 'opus[1m]'), True, False)]:
            with self.subTest(args=args):
                self.launch(*args)
                out = f.cmd('cc-handover', 'green', '--new', '--claude', '--dry-run')
                self.assertEqual('--model ' in out, model)
                self.assertEqual('--effort ' in out, effort)
        self.assertFalse(f.log())

    def test_ambiguous_launch_flags(self):
        f = self.f
        for args in [('--model', 'opus', '--model=sonnet'),
                     ('--effort=high', '--effort', 'medium'),
                     ('--model', 'codex'), ('--model', '--account'),
                     ('--effort', 'bad'), ('--effort',)]:
            with self.subTest(args=args):
                self.launch(*args)
                f.cmd('cc-handover', 'green', '--new', '--dry-run', fail=True)
                self.assertIn('Claude launch', f.last_err)
        self.state('working')
        f.cmd('cc-handover', '--new', '--claude', fail=True, **self.env)
        self.assertFalse(self.ticket.exists())
        self.assertFalse(self.transfer.exists())
        self.assertFalse(f.log())

    def state(self, state, **kw):
        f = self.f
        put(self.registry, dict(read(self.registry),
            status='busy' if state == 'working' else 'idle',
            statusUpdatedAt=int(time.time()*1000)))
        command = shlex.join(['python3', '-c',
            'import subprocess,sys; subprocess.run(sys.argv[1:4],input=sys.argv[4],'
            'text=True,check=True)', 'sh', str(REPO/'hooks/wezterm-pane-state.sh'),
            state, json.dumps(dict(session_id=f.claude, **kw))])
        subprocess.run(['script', '-qec', command, '/dev/null'], cwd=f.home,
                       env={**f.env, **self.env}, stdin=subprocess.DEVNULL,
                       timeout=5, check=True)

    def test_idle(self):
        f = self.f
        f.cmd('cc-handover', 'green', '--new', '--tab')
        entry = read(self.transfer)
        self.assertIn('cc-codex accept ' + entry['token'], f.log())
        self.assertNotIn('rename', f.log())
        self.assertFalse((f.cc/'fleet/gathered/14').exists())
        f.cmd('cc-handover', 'green', '--new', '--again', fail=True)
        self.assertEqual(f.log().count('spawn '), 1)

    def test_explicit_claude_preserves_login(self):
        f = self.f
        self.launch('--dangerously-skip-permissions', '--effort', 'medium',
                    '--model', 'claude-opus-5-6', '--name', 'green',
                    '--session-id', f.claude, '--', 'private prompt')
        put(f.cc/'accounts', 'personal ~/.claude - *\nwork ~/.claude-work -\n')
        put(f.cc/'account-limits', 'personal * 5h 100 90\npersonal * fallback work\n')
        now = int(time.time())
        put(f.cc/'cache/rate-limits', f'{now}\t99\t{now+600}\t0\t{now+600}\t0\n')
        control = f.cmd('cc-spawn', '--name', 'control', '--dry-run', '--', 'test')
        self.assertIn('.claude-work', control)
        self.state('working')
        out = f.cmd('cc-handover', '--new', '--tab', '--claude', '--dry-run', **self.env)
        self.assertIn('--model claude-opus-5-6', out)
        self.assertIn('--effort medium', out)
        self.assertFalse(self.ticket.exists())
        f.cmd('cc-handover', '--new', '--tab', '--claude', **self.env)
        self.assertEqual(read(self.ticket)['options']['account'], 'personal')
        self.assertNotIn('private prompt', self.ticket.read_text())
        self.state('done')
        e = self.pending()
        self.assertIn('--session-id ' + e['receiver'], f.log())
        self.assertIn('--effort medium', f.log())
        self.assertIn('--model claude-opus-5-6', f.log())
        self.assertNotIn('.claude-work', f.log())
        self.assertIn('rebind the project checker', f.log())
        self.assertIn('cc-codex accept ' + e['token'], f.log())
        # The map alone is insufficient without a live receiver registration.
        put(f.cc/'wezterm-sessions/14', e['receiver'])
        f.cmd('cc-codex', 'accept', e['token'], WEZTERM_PANE='14',
              CLAUDE_CODE_SESSION_ID=e['receiver'], fail=True)
        self.assertEqual(read(self.transfer)['state'], 'pending')

    def pending(self):
        for _ in range(200):
            if self.transfer.exists() and read(self.transfer)['state'] == 'pending':
                break
            time.sleep(.05)
        self.assertFalse(self.ticket.exists())
        if not self.transfer.exists():
            self.fail(self.f.cmd('cc-codex', 'status'))
        e = read(self.transfer)
        self.assertEqual(e['state'], 'pending')
        return e

    def test_busy_keep(self):
        f = self.f
        self.state('working')
        args = ('cc-handover', '--new', '--keep', '--tab', '--why', 'context')
        f.cmd(*args, '--dry-run', **self.env)
        self.assertFalse(self.ticket.exists())
        self.assertIn('Stop', f.cmd(*args, **self.env))
        self.assertTrue(self.ticket.exists())
        self.assertFalse(self.transfer.exists())
        f.cmd(*args, fail=True, **self.env)
        self.assertFalse(f.log())
        self.state('done')
        e = self.pending()
        self.assertIn('cc-codex accept ' + e['token'], f.log())
        self.assertIn('cc-codex coord takeover', f.log())
        self.assertIn('--name green-next', f.log())
        self.assertNotIn('rename', f.log())
        self.assertNotIn('kill-pane', f.log())
        self.assertEqual(read(self.ledger)['leader'], f.claude)
        # Register the exact Claude UUID allocated by cc-spawn.
        sid = f.add_claude(14, 'green-next')
        path = next(p for p in (f.cc/'sessions').glob('*.json')
                    if read(p)['sessionId'] == sid)
        put(path, dict(read(path), sessionId=e['receiver']))
        put(f.cc/'wezterm-sessions/14', e['receiver'])
        receiver = dict(sid=e['receiver'], pane=14, claude=True)
        f.coord('takeover', fail=True, **receiver)
        f.cmd('cc-codex', 'accept', e['token'], fail=True, **self.env)
        hold = f.cc/'fleet/hold'/e['receiver']
        put(hold, 'wait')
        f.cmd('cc-codex', 'accept', e['token'], WEZTERM_PANE='14',
              CLAUDE_CODE_SESSION_ID=e['receiver'], fail=True)
        hold.unlink()
        f.cmd('cc-codex', 'accept', e['token'], WEZTERM_PANE='14',
              CLAUDE_CODE_SESSION_ID=e['receiver'])
        f.coord('review', **receiver)
        f.coord('takeover', **receiver)
        self.assertEqual(read(self.ledger)['leader'], e['receiver'])
        f.coord('update', 'old leader', fail=True, **self.source)
        f.cmd(*args, fail=True, **self.env)
        self.assertEqual(f.log().count('spawn '), 1)

    POLISH = ('<cross-session-message from="uds:/run/user/1/cc-socks/2.sock" '
              'from-name="wezterm-t3-ui-owner" from-mode="bypass">\n'
              'READY: polish for the T3 window. Patch: polish2.patch\n</cross-session-message>')
    ASKED = ('queue-operation', 900, dict(operation='enqueue', content=POLISH))
    BLOCK = ('system', 1000, dict(subtype='informational', promptSubmitEnding=dict(
        ending=dict(kind='blocked_by_hook'))))

    def late(self, sid, *rows, tail=''):
        """A message to the frozen source: its clock moves as Claude moves it, and `rows`
        (type, ms after or None, more) reach its transcript"""
        f = self.f
        f.cmd('cc-handover', 'green', '--to', 'green-next')
        e = read(self.transfer)
        seen = int(e['origins'][f.claude][1])
        blocked = subprocess.run([REPO/'hooks/cc-hold.sh', 'prompt'],
            env={**f.env, **self.env}, cwd=f.home, text=True, capture_output=True,
            input=json.dumps(dict(session_id=f.claude, prompt=self.POLISH)))
        self.assertEqual(blocked.returncode, 2)
        put(self.registry, dict(read(self.registry), statusUpdatedAt=seen+1020))

        def stamp(ms):
            return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(ms//1000)) + f'.{ms%1000:03}Z'
        with (f.cc/'projects/test'/(f.claude+'.jsonl')).open('a') as out:
            for kind, after, more in [('assistant', -500, {}), *rows]:
                at = {} if after is None else dict(timestamp=stamp(seen+after))
                print(json.dumps(dict(type=kind, **at, **more)), file=out)
            out.write(tail)
        return ('cc-codex', 'accept', e['token']), dict(WEZTERM_PANE='13',
                                                        CLAUDE_CODE_SESSION_ID=sid)

    def test_blocked_prompt_changes_source_clock(self):
        f = self.f
        sid = f.add_claude(13, 'green-next')
        accept, env = self.late(sid, self.ASKED, self.BLOCK, ('data-flow-records', None, {}))
        out = f.cmd(*accept, **env)
        self.assertEqual(read(self.transfer)['state'], 'accepted')
        self.assertIn('From wezterm-t3-ui-owner to green, blocked as it was frozen', out)
        self.assertIn('\n| READY: polish for the T3 window. Patch: polish2.patch\n| </cross', out)
        f.coord('takeover', sid=sid, pane=13, claude=True)
        self.assertEqual(read(self.ledger)['leader'], sid)

    def test_source_activity_after_the_freeze(self):
        f = self.f
        sid = f.add_claude(13, 'green-next')
        late, transcript = self.BLOCK, f.cc/'projects/test'/(f.claude+'.jsonl')
        for rows, tail, why in [
                ([self.ASKED, late, ('user', 1005, {}), ('assistant', 1010, {})], '', 'has user'),
                ([('assistant', 500, {}), late], '', 'has assistant'),
                # A row written late, with a time before the freeze, hides nothing before it
                ([('user', 500, {}), ('assistant', 600, {}), ('attachment', -10, {}), late], '', 'has user'),
                ([self.ASKED, ('attachment', -10, {}), late], '', 'has attachment'),
                ([late, ('system', 1001, dict(subtype='informational', promptSubmitEnding='x')),
                  ('user', 1002, {})], '', 'has user'),
                ([('api-request', 500, {}), late], '', 'has api-request'),
                ([('brand-new', 500, {}), late], '', 'has brand-new'),
                ([('brand-new', None, {}), late], '', 'has brand-new'),
                ([('system', 500, dict(subtype='compact_boundary')), late], '', 'has system compact_boundary'),
                ([late], '{"type": garbled}\n', 'has unreadable'),
                ([late], '{"type":"assis', 'cut off'),
                ([self.ASKED], '', 'not a blocked message'),
                ([('system', -400, late[2])], '', 'not a blocked message'),
                ([('system', 1020-2001, late[2])], '', 'not a blocked message')]:
            with self.subTest(why=why, rows=rows):
                accept, env = self.late(sid, *rows, tail=tail)
                f.cmd(*accept, fail=True, **env)
                self.assertRegex(f.last_err, 'source activity after transfer: .*'+why)
                self.assertEqual(read(self.transfer)['state'], 'pending')
                f.coord('takeover', sid=sid, pane=13, claude=True, fail=True)
                self.assertEqual(read(self.ledger)['leader'], f.claude)
                self.transfer.unlink()
                transcript.write_text('{"type":"user","message":{"content":"test task"}}\n')

    def test_t3_source_counts_blocked_turns(self):
        code = """if 1:
            import contextlib, sys; sys.path.insert(0, sys.argv[1])
            import t3_handover as h
            class Look:
                stopped = True
                def __init__(self, sid): self.provider, self.stamp = sys.argv[2], sys.argv[3]
            def blocks(sid, since):
                if sys.argv[4] == '0': raise ValueError('not a blocked message')
                return int(sys.argv[4])
            h.Look, h.only_blocked = Look, blocks
            h.asking, h.t3_frozen.SETTLING = contextlib.nullcontext, 0
            h.t3_frozen.blocked_turns = lambda t3, now, seen, since: blocks(now, since)
            h.unchanged('x', 't3 4 completed', 0)"""
        for provider, stamp, blocks, why in [
                ('claude', 't3 4 completed', 0, ''), ('codex', 't3 4 completed', 0, ''),
                ('claude', 't3 5 completed', 1, ''), ('claude', 't3 6 failed', 2, ''),
                ('claude', 't3 6 completed', 1, '2 turns, 1 of them blocked'),
                ('claude', 't3 5 completed', 0, 'not a blocked message'),
                ('codex', 't3 5 completed', 1, ''),
                ('codex', 't3 5 completed', 0, 'source activity after transfer: not a blocked message')]:
            with self.subTest(provider=provider, stamp=stamp, blocks=blocks):
                r = subprocess.run(['python3', '-B', '-c', code, REPO/'fleet', provider, stamp, str(blocks)],
                                   env=self.f.env, text=True, capture_output=True)
                self.assertEqual(bool(r.returncode), bool(why), r.stderr)
                self.assertIn(why, r.stderr)

    def wait_note(self, **more):
        put(self.f.root/'into-t3'/(self.f.claude+'.json'), dict(
            dict(sid=self.f.claude, name_now='green', since=time.time()-600, row=None,
                 waiter=os.getpid()), **more))

    def test_status_says_what_a_wait_is_for(self):
        f = self.f
        put(f.bin/'ccx', '#!/bin/bash\n[[ $1 == --tasks ]] && '
            "printf '4242\\t-\\twezterm cli list\\n'\n")
        for state, says in [('shell', 'a background command still runs: pid 4242 wezterm cli list'),
                            ('busy', 'its turn has not ended'), ('idle', 'about to start')]:
            put(self.registry, dict(read(self.registry), status=state))
            self.wait_note()
            line = next(x for x in f.cmd('cc-codex', 'status').splitlines() if 'goes to T3' in x)
            self.assertIn(f'{f.claude} green goes to T3 once it stops, waiting 10m: ', line)
            self.assertIn(says, line)
        gone = subprocess.Popen(['true'])
        gone.wait()
        self.wait_note(waiter=gone.pid)
        self.assertIn('nothing waits for it any more', f.cmd('cc-codex', 'status'))

    def test_status_remembers_a_failure(self):
        f = self.f
        path = f.root/'into-t3'/(f.claude+'.failed')
        put(path, dict(name='green', why='it stopped without accepting', at=time.time()-120))
        self.assertIn('green was not handed over, 2m ago: it stopped without accepting',
                      f.cmd('cc-codex', 'status'))
        put(self.transfer, dict(state='accepted', token='x', path='y'))
        self.assertNotIn('was not handed over', f.cmd('cc-codex', 'status'))
        self.transfer.unlink()
        put(path, dict(name='green', why='old', at=time.time()-90000))
        self.assertNotIn('was not handed over', f.cmd('cc-codex', 'status'))

    def test_brief_from_long_transcript_lines(self):
        f = self.f
        before, after = (f.home/f'tasks/{x}_1.output' for x in ('before', 'after'))
        put(before, 'built')
        put(after, 'built')
        image = base64.b64encode(random.Random(1).randbytes(740_000)).decode()
        with (f.cc/'projects/test'/(f.claude+'.jsonl')).open('a') as out:
            print(json.dumps(dict(type='tool', content=f'{before} {image} {after}')), file=out)
        # f.cmd gives up after 15 s
        brief = f.cmd('cc-handover', 'green')
        self.assertIn(str(before), brief)
        self.assertIn(str(after), brief)

    def test_unsafe(self):
        f = self.f
        self.state('working')
        args = ('cc-handover', '--new', '--tab')
        f.cmd(*args, 'green', fail=True)
        hold = f.cc/'fleet/hold'/f.claude
        put(hold, 'wait')
        f.cmd(*args, fail=True, **self.env)
        hold.unlink()
        lock = os.open(self.ledger.parent/'coordinator', os.O_RDONLY)
        try:
            fcntl.flock(lock, fcntl.LOCK_SH)
            f.cmd(*args, fail=True, **self.env)
            self.assertIn('check still running', f.last_err)
        finally:
            os.close(lock)
        for state, payload in [('working', {}), ('errored', {}), ('ended', {}),
                               ('done', dict(stop_hook_active=True)),
                               ('done', dict(session_crons=[{}])),
                               ('done', dict(background_tasks=[dict(type='shell')]))]:
            self.state('working')
            f.cmd(*args, **self.env)
            self.state(state, **payload)
            self.assertFalse(self.ticket.exists())
            self.assertFalse(self.transfer.exists())
        self.assertFalse(f.log())

    def test_terminal_closes_as_the_request_is_taken(self):
        f = self.f
        self.state('working')
        f.cmd('cc-handover', '--new', '--keep', '--tab', **self.env)
        put(f.bin/'mv', '#!/bin/bash\n/usr/bin/mv "$@"\n'
            '[[ $1 != */claude-stop/* ]] || kill -HUP $PPID\n')
        (f.bin/'mv').chmod(0o755)
        self.state('done')
        self.pending()

    def test_hold_between_request_and_stop(self):
        f = self.f
        self.state('working')
        f.cmd('cc-handover', '--new', **self.env)
        self.assertIn('awaiting clean Stop', f.cmd('cc-codex', 'status'))
        hold = f.cc/'fleet/hold'/f.claude
        put(hold, 'wait')
        self.state('done')
        error = f.root/'errors'/f.claude
        for _ in range(600):
            if error.exists():
                break
            time.sleep(.05)
        self.assertIn('hold', error.read_text())
        self.assertTrue(hold.exists())
        self.assertFalse(self.ticket.exists())
        self.assertFalse(self.transfer.exists())
        self.assertFalse(f.log())

    def test_changed_launch_at_stop(self):
        f = self.f
        self.launch('--model', 'opus', '--effort', 'medium')
        self.state('working')
        f.cmd('cc-handover', '--new', '--tab', **self.env)
        put(self.ticket, dict(read(self.ticket), launch=['--effort', 'max']))
        self.state('done')
        error = f.root/'errors'/f.claude
        for _ in range(600):
            if error.exists():
                break
            time.sleep(.05)
        self.assertIn('Claude launch changed', error.read_text())
        self.assertFalse(self.ticket.exists())
        self.assertFalse(self.transfer.exists())
        self.assertFalse(f.log())

    def test_private_spawn_diagnostics(self):
        f = self.f
        # Simulate an unknown launcher error echoing the full invocation.
        put(f.bin/'cc-spawn', '#!/bin/bash\necho "private $HOME $*" >&2\nexit 7\n')
        f.cmd('cc-handover', 'green', '--new', '--tab', fail=True)
        self.assertEqual(f.last_err.strip().splitlines()[-1],
                         'cc-codex: cc-spawn exit 7, launch failed')
        self.assertNotIn('private', f.last_err)
        self.assertNotIn('cc-codex accept', f.last_err)
        self.assertEqual(read(self.transfer)['state'], 'uncertain')
        self.assertFalse(f.log())

    def stop_with_list_failures(self, second):
        f = self.f
        self.state('working')
        f.cmd('cc-handover', '--new', '--tab', '--claude', **self.env)
        # Inject only after the one-turn request. The first list returns
        # partial stdout and the same timeout status as the Windows bridge.
        mux = f.bin/'wzcli'
        put(mux, mux.read_text().replace('case "$1" in', '''
if [[ "$*" == "list --format json" ]]; then
    echo "${WZCLI_TIMEOUT:-5}" >>"$HOME/lookups"
    if [[ ${WZCLI_TIMEOUT:-5} == 5 ]]; then
        echo '[{'
        exit 124
    fi
    ''' + second + '''
fi
case "$1" in'''))
        self.state('done')

    def stopped_error(self):
        error = self.f.root/'errors'/self.f.claude
        for _ in range(600):
            if error.exists():
                break
            time.sleep(.05)
        self.assertFalse(self.ticket.exists())
        self.assertFalse(self.transfer.exists())
        self.assertFalse(self.f.log())
        return error.read_text()

    def test_stop_retries_only_failed_lists(self):
        self.stop_with_list_failures('true')
        self.pending()
        # Initial verify, transfer preflight, workspace and locked verify, then off WSL
        # cc-spawn's one unretried look for a tab with room, and one for the source's window
        self.assertEqual((self.f.home/'lookups').read_text().split(),
                         ['5', '20'] * 4 + ['5'] + ['5', '20'])
        self.assertEqual(self.f.log().count('spawn '), 1)

    def test_stop_list_retry_exhausted(self):
        self.stop_with_list_failures('exit 124')
        self.assertIn('124', self.stopped_error())
        self.assertEqual((self.f.home/'lookups').read_text().split(), ['5', '20'])

    def test_missing_pane_does_not_retry(self):
        f = self.f
        self.state('working')
        f.cmd('cc-handover', '--new', '--tab', **self.env)
        mux = f.bin/'wzcli'
        put(mux, mux.read_text().replace('list) cat "$HOME/panes"',
                                         'list) echo list >>"$HOME/lookups"; echo "[]"'))
        self.state('done')
        self.assertIn('pane unavailable', self.stopped_error())
        self.assertEqual((f.home/'lookups').read_text().split(), ['list'])

    def test_source_activity_during_locked_lookup(self):
        self.stop_with_list_failures('''
    if [[ $(wc -l <"$HOME/lookups") == 8 ]]; then
        file=$(echo "$HOME"/.claude/sessions/*.json)
        jq '.statusUpdatedAt += 1' "$file" >"$file.tmp" && mv "$file.tmp" "$file"
    fi''')
        self.assertIn('source changed', self.stopped_error())

    def test_failed_send_is_not_retried(self):
        f = self.f
        f.add_claude(13, 'red')
        put(f.home/'fail', '')
        f.cmd('cc-handover', 'green', '--to', 'red', fail=True)
        self.assertEqual(f.log().count('send-text'), 1)
        self.assertEqual(read(self.transfer)['state'], 'uncertain')

    def test_failed_window_lookup_at_stop(self):
        f = self.f
        # Use the WSL tab path. Fail only cc-spawn's lookup after the source,
        # workspace and check guards have all passed.
        (f.bin/'wezterm').symlink_to('/bin/true')
        spawn = f.bin/'cc-spawn'
        put(spawn, spawn.read_text().replace('exec ', 'export TEST_OPEN=1\nexec '))
        mux = f.bin/'wzcli'
        put(mux, mux.read_text().replace('case "$1" in', '''
if [[ $1 == list && -n $TEST_OPEN ]]; then
    echo "${WZCLI_TIMEOUT:-5}" >>"$HOME/lookups"
    echo "sensitive diagnostic $HOME" >&2
    exit 124
fi
case "$1" in'''))
        self.state('working')
        f.cmd('cc-handover', '--new', '--tab', '--claude', **self.env)
        self.state('done')
        error = f.root/'errors'/f.claude
        for _ in range(600):
            if error.exists():
                break
            time.sleep(.05)
        record = read(self.transfer)
        self.assertEqual(record['state'], 'uncertain')
        notice = error.read_text()
        self.assertIn('window lookup timed out', notice)
        self.assertIn('exit 1', notice)
        self.assertLess(len(notice), 180)
        for secret in (str(f.home), record['token'], 'sensitive', 'brief', 'accept'):
            self.assertNotIn(secret, notice)
        self.assertEqual((f.home/'lookups').read_text().split(), ['5', '20'])
        self.assertFalse(f.log())
        f.cmd('cc-handover', 'green', '--new', '--tab', fail=True)
        self.assertFalse(f.log())

    def full_mux(self, wait):
        """The real cc-spawn on the WSL path, refused while $HOME/full exists."""
        f = self.f
        (f.bin/'wezterm').symlink_to('/bin/true')
        spawn = f.bin/'cc-spawn'
        put(spawn, spawn.read_text().replace(
            'exec ', f'export CC_SPAWN_CAPACITY_WAIT={wait}\nexec '))
        put(f.bin/'claude', '#!/bin/bash\necho started >>"$HOME/started"\n')
        (f.bin/'claude').chmod(0o755)
        put(f.home/'full', '')
        mux = f.bin/'wzcli'
        put(mux, mux.read_text().replace('case "$1" in', r'''
if [[ $1 == spawn ]]; then
    if [[ -f $HOME/full ]]; then
        echo refused >>"$HOME/refusals"
        echo '07:45:47.143  ERROR  wezterm > unexpected response Ok(ErrorResponse(ErrorResponse { reason: "Error: Spawning in domain `cap`: sensitive cwd=None: spawn: request ssh pty: RequestDenied: Channel opening failure: channel 44 error (2) open failed" })); terminating' >&2
        exit 1
    fi
    echo "$@" >>"$HOME/actions"
    while [[ $1 != -- ]]; do shift; done
    shift
    "$@" </dev/null >/dev/null 2>&1 &
    echo 14
    exit 0
fi
case "$1" in''', 1))

    def hand_over(self, *args):
        f = self.f
        p = subprocess.Popen([f.bin/'cc-handover', 'green', '--new', '--tab', *args],
                             env=f.env, cwd=f.home, text=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.stderr.close)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        for _ in range(200):
            if self.transfer.exists() and read(self.transfer).get('launch'):
                break
            time.sleep(.05)
        e = read(self.transfer)
        self.assertEqual((e['state'], e['launch']),
                         ('dispatching', dict(result='ssh-session-refused', waiting=True)))
        return p

    def test_capacity_freed_while_waiting(self):
        f = self.f
        idle = f.add_claude(13, 'spare')
        self.full_mux(30)
        p = self.hand_over()
        # What a cleanup needs must not block on the waiting launch
        began = time.monotonic()
        f.cmd('cc-codex', 'guard', '13', idle, 'close')
        f.cmd('cc-roster')
        f.cmd('wzcli', 'list', '--format', 'json')
        f.cmd('cc-account', 'of', idle)
        self.assertIn('waiting for an SSH session', f.cmd('cc-codex', 'status'))
        self.assertLess(time.monotonic() - began, 4)
        self.assertIsNone(p.poll())
        (f.home/'full').unlink()
        self.assertEqual(p.wait(timeout=25), 0, p.stderr.read())
        e = read(self.transfer)
        self.assertEqual((e['state'], e['pane']), ('pending', '14'))
        self.assertNotIn('launch', e)
        for _ in range(60):
            if (f.home/'started').exists():
                break
            time.sleep(.05)
        time.sleep(.3)
        self.assertEqual((f.home/'started').read_text().split(), ['started'])
        self.assertEqual(f.log().count('spawn '), 1)

    def test_capacity_never_freed(self):
        f = self.f
        self.full_mux(1)
        p = self.hand_over()
        self.assertNotEqual(p.wait(timeout=20), 0)
        err = p.stderr.read()
        self.assertIn('cc-spawn exit 75, ssh-session-refused, nothing started', err)
        self.assertNotIn('sensitive', err)
        e = read(self.transfer)
        self.assertEqual((e['state'], e['launch']), ('refused', dict(
            result='ssh-session-refused', waiting=False, started=False)))
        self.assertNotIn('pane', e)
        for out in (f.cmd('cc-codex', 'status'), f.coord('status', **self.source)):
            self.assertIn('no SSH session free, nothing started', out)
        # Still a reservation: no second handover, no acceptance, no takeover
        (f.home/'full').unlink()
        f.cmd('cc-handover', 'green', '--new', '--tab', fail=True)
        sid = f.add_claude(13, 'other')
        f.cmd('cc-codex', 'accept', e['token'], WEZTERM_PANE='13',
              CLAUDE_CODE_SESSION_ID=sid, fail=True)
        f.coord('takeover', sid=sid, pane=13, claude=True, fail=True)
        self.assertEqual(read(self.transfer), e)
        # Only a shell outside any agent releases it, then one launch goes through
        f.cmd('cc-codex', 'cancel', e['token'], fail=True, **self.env)
        self.assertTrue(self.transfer.exists())
        f.cmd('cc-codex', 'cancel', e['token'])
        self.assertFalse(self.transfer.exists())
        f.cmd('cc-handover', 'green', '--new', '--tab')
        self.assertEqual(read(self.transfer)['state'], 'pending')
        self.assertEqual(f.log().count('spawn '), 1)

    def test_hold_during_capacity_wait(self):
        f = self.f
        self.full_mux(30)
        p = self.hand_over()
        put(f.cc/'fleet/hold'/f.claude, 'wait')
        (f.home/'full').unlink()
        self.assertNotEqual(p.wait(timeout=20), 0)
        self.assertEqual(read(self.transfer)['state'], 'refused')
        self.assertFalse(f.log())
        self.assertFalse((f.home/'started').exists())

    def test_warning(self):
        f = self.f
        def nag(used):
            fields = [used//10000, 1000000, *(['-']*9), used, 'claude-opus-5-5',
                      0, 'statusLine', '-', int(time.time())]
            put(f.cc/'cache/context'/f.claude, '\t'.join(map(str, fields))+'\n')
            return subprocess.check_output([REPO/'hooks/cc-context-nag.sh'],
                input=json.dumps(dict(session_id=f.claude, cwd=str(f.home))),
                text=True, cwd=f.home, env=f.env)
        put(f.cc/'cache/context-nag'/(f.claude+'.typed'), str(int(time.time())))
        self.assertFalse(nag(119999))
        self.assertIn('120k', nag(120000))
        msg = nag(160000)
        self.assertIn('--claude', msg)
        self.assertIn('Stop', msg)
        self.assertNotIn('--keep', msg)
        self.assertIn('200k', nag(200000))
        self.assertFalse(nag(200001))
        put(f.cc/'fleet/hold'/f.claude, 'wait')
        self.assertNotIn('--new', nag(210000))
        self.assertFalse(f.log())
        self.assertFalse(self.ticket.exists())

    def test_codex_leader_cooldown(self):
        f = self.f
        token = str(uuid.uuid4())
        put(self.transfer, dict(token=token, receiver=f.sid, state='accepted'))
        put(self.ledger, dict(read(self.ledger), leader=f.sid))
        put(f.record, dict(read(f.record), inherited=token))
        f.hook('UserPromptSubmit', prompt='continue')
        f.tokens(15000)
        f.hook('PostToolUse')
        self.assertIn('baseline', read(f.record))
        f.tokens(81000)
        self.assertNotIn('FLEET_HANDOVER_READY', f.hook('PostToolUse'))
        put(f.record, dict(read(f.record), baseline=int(time.time())-610))
        f.tokens(82000)
        self.assertIn('FLEET_HANDOVER_READY', f.hook('PostToolUse'))
        self.assertFalse(f.hook('PostToolUse'))
        self.assertFalse(f.log())


if __name__ == '__main__':
    unittest.main()
