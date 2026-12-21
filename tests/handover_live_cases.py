"""Run with python3 -B tests/handover_live_cases.py -v on Linux.

Exercise the checkout against disposable terminals and the simulated mux from
tests/fleet.py. A failing assertion describes the required behaviour.
"""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import unittest
import uuid

sys.dont_write_bytecode = True
import fleet

REPO, put = fleet.REPO, fleet.put


def read(path):
    return json.loads(path.read_text())


class LiveCases(unittest.TestCase):
    def setUp(self):
        # Compose the fixture so that unittest does not rerun its test methods.
        self.f = f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.cmd = f.cmd
        self.green = next((f.cc / 'sessions').glob('*.json'))
        row = read(self.green)
        put(self.green, {**row, 'startedAt': row['statusUpdatedAt']})
        self.green_env = dict(WEZTERM_PANE='12', CLAUDE_CODE_SESSION_ID=f.claude)
        self.transfer = f.root / 'transfers' / f.claude
        self.ledger = f.home / 'docs/notes/.fleet-coordinator.json'
        self.maps = f.cc / 'wezterm-sessions'
        self.state = f.cc / 'wezterm-state'
        self.snapshot = f.cc / 'cache/fleet-live'
        self.digest = f.cc / 'cache/fleet-digest'

    def refresh(self):
        self.cmd('cc-roster', '--digest')

    def blue_accepts(self):
        entry = read(self.transfer)
        self.assertEqual(entry['state'], 'pending')
        self.assertIn('test task', Path(entry['path']).read_text())
        self.cmd('cc-codex', 'accept', entry['token'], CODEX_THREAD_ID=self.f.sid)
        self.assertEqual(read(self.transfer)['state'], 'accepted')

    def test_active_workers_visible_without_picker_authority(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='checking')
        put(self.green, {**read(self.green), 'status': 'busy'})
        f.cli(13, '--no-daemon', name='observer')
        self.refresh()
        self.assertIn('#picker\t13\tinteractive\tobserver', self.digest.read_text())
        for rows in (self.cmd('cc-roster'), self.snapshot.read_text(), self.cmd('cc-peers', '--tsv')):
            for sid in (f.sid, f.claude):
                self.assertEqual(rows.count(sid), 1, rows)
            self.assertNotIn('observer', rows)
        self.cmd('cc-roster', '--sid', '13', fail=True)
        self.assertFalse(f.log())

    def test_broken_registry_neighbour(self):
        self.f.hook('UserPromptSubmit', prompt='working')
        put(self.green, {**read(self.green), 'status': 'busy'})
        put(self.f.cc / 'sessions/0.json', '{"pid":')
        self.refresh()
        live = [r for r in self.digest.read_text().splitlines() if not r.startswith('#')]
        views = {'roster': self.cmd('cc-roster'), 'snapshot': self.snapshot.read_text(),
                 'peers': self.cmd('cc-peers', '--tsv'), 'digest': '\n'.join(live)}
        self.assertEqual({key: (self.f.sid in rows, self.f.claude in rows)
                          for key, rows in views.items()}, dict.fromkeys(views, (True, True)))

    def test_bad_codex_projection(self):
        put(self.f.root / 'live/13.json', [])
        peers = self.cmd('cc-peers', '--tsv')
        self.assertIn(self.f.sid, self.cmd('cc-roster'))
        self.assertIn(self.f.claude, peers)
        self.assertIn(self.f.sid, peers)

    def test_inactive_codex_is_only_a_digest_hint(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='interrupted')
        # A recycled PID with a different birth tick leaves every file in place.
        for path in (f.record, f.root / 'live/11.json'):
            put(path, {**read(path), 'birth': '0'})
        self.refresh()
        self.assertIn('#inactive\t11\t' + f.sid, self.digest.read_text())
        for rows in (self.cmd('cc-roster'), self.snapshot.read_text(), self.cmd('cc-peers', '--tsv')):
            self.assertNotIn(f.sid, rows)
            self.assertIn(f.claude, rows)
        self.cmd('cc-codex', 'guard', '11', f.sid, 'message', fail=True)
        self.assertFalse(f.log())

    def test_unnamed_codex_in_review(self):
        self.f.cli(13, '--no-daemon')
        self.f.cli(14, '--no-daemon', name='named')
        review = self.f.coord('review')
        self.assertIn('#picker\t13\tinteractive\t\t', self.digest.read_text())
        self.cmd('cc-roster', '--row', '13', fail=True)
        self.assertIn('pane 14', review)
        self.assertIn('pane 13', review)

    @unittest.skipUnless(Path('/usr/bin/wezterm').exists(), 'needs Linux WezTerm')
    def test_orphaned_claude_hook_in_picker(self):
        f = self.f
        # Exit without SessionEnd after a real Claude hook, leaving its map and state.
        sid = str(uuid.uuid4())
        command = shlex.join(['python3', '-c',
                              'import subprocess,sys; subprocess.run(sys.argv[1:4],'
                              'input=sys.argv[4],text=True,check=True)',
                              'sh', str(REPO / 'hooks/wezterm-pane-state.sh'), 'working',
                              json.dumps({'session_id': sid})])
        subprocess.run(['script', '-qec', command, '/dev/null'], env={**f.env, 'WEZTERM_PANE': '13'},
                       stdin=subprocess.DEVNULL, cwd=f.home, timeout=5, check=True)
        self.assertEqual((self.maps / '13').read_text().strip(), sid)
        self.assertIn('working', (self.state / '13').read_text())
        f.hook('UserPromptSubmit', prompt='active control')
        self.refresh()
        self.assertNotIn(sid, self.snapshot.read_text())

        # Execute the same decision that contributes a chat to LEADER+w.
        lua = (REPO / 'wezterm.lua').read_text()

        def block(start, end='\nend\n'):
            pos = lua.index(start)
            stop = lua.index(end, pos)
            return lua[pos:stop] + ('\nend\n' if end == '\nend\n' else '')

        config = f.home / 'orphan.lua'
        put(config, '\n'.join([
            (REPO / 'tests/picker.lua').read_text().split('-- INSERT')[0],
            block('local function digest_rows('),
            block('local UNINFORMATIVE =', '-- dropped to keep'),
            block('local function is_working(', 'local function pane_dir('),
            block('local FRESH_SECONDS =', 'local function pane_status('),
            block('local function pane_status('), block('function digest.workspace_chat('),
            """
assert(digest.workspace_chat(11, "zsh") == "working")
assert(digest.workspace_chat(12, "✳ Green") == "fresh")
local orphan = digest.workspace_chat(13, "zsh")
engine.log_info("orphan status " .. tostring(orphan))
return {}
"""]))
        result = subprocess.run(['/usr/bin/wezterm', '--config-file', config, 'ls-fonts'],
                                cwd=f.home, env=f.env, capture_output=True, text=True, timeout=8)
        self.assertRegex(result.stderr, 'orphan status (nil|ended)', result.stderr)

    def test_recycled_claude_pid(self):
        # The registry now points at the Python test runner.
        row = read(self.green)
        self.green.unlink()
        put(self.green.with_name(f'{os.getpid()}.json'), {**row, 'pid': os.getpid()})
        self.refresh()
        self.cmd('cc-codex', 'guard', '12', self.f.claude, 'to', fail=True)
        for rows in (self.cmd('cc-roster'), self.snapshot.read_text(), self.cmd('cc-peers', '--tsv')):
            self.assertNotIn(self.f.claude, rows)
            self.assertIn(self.f.sid, rows)

    def duplicate_map(self):
        old = time.time() - 60
        os.utime(self.maps / '11', (old, old))
        put(self.maps / '13', self.f.sid + '\n')

    def test_duplicate_codex_map_in_roster(self):
        self.duplicate_map()
        self.refresh()
        pane = self.cmd('cc-roster', '--pane', 'blue').strip()
        digest = [r.split('\t')[0] for r in self.digest.read_text().splitlines()
                  if not r.startswith('#') and self.f.sid in r]
        self.assertEqual((pane, digest), ('11', ['11']))

    def test_duplicate_codex_map_cannot_redirect(self):
        f = self.f
        self.duplicate_map()
        # routing only: an idle fixture never turns busy, so Enter's receipt wait (2x6s)
        # would outlast the timeout
        result = subprocess.run([REPO / 'bin/wz', 'send', '--paste', 'blue', 'fixture'],
                                cwd=f.home, env=f.env, capture_output=True, text=True, timeout=10)
        self.assertNotIn('--pane-id 13', f.log())
        if result.returncode:
            self.assertIn('terminal', result.stderr)
            self.assertFalse(f.log())
        else:
            self.assertIn('--pane-id 11', f.log())

    def test_codex_missing_map_blocks_recovery(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='still working')
        (self.maps / '11').unlink()
        self.cmd('cc-roster', '--row', 'blue', fail=True)
        self.cmd('cc-handover', f.sid, '--to', 'green', fail=True)
        self.assertFalse(f.log())
        self.assertFalse(f.trans.exists())

    def test_unmapped_busy_claude_blocks_recovery(self):
        put(self.green, {**read(self.green), 'status': 'busy'})
        (self.maps / '12').unlink()
        self.cmd('cc-handover', self.f.claude, '--to', 'blue', fail=True)
        self.assertFalse(self.f.log())
        self.assertFalse(self.transfer.exists())

    def test_mixed_to_refuses_draft_before_reservation(self):
        f = self.f
        put(f.home/'composer', '› unfinished')
        self.cmd('cc-handover', 'green', '--to', 'blue', fail=True)
        self.assertFalse(self.transfer.exists())
        f.hook('Stop', last_assistant_message='ready')
        put(f.home/'composer', '❯ unfinished')
        self.cmd('cc-handover', 'blue', '--to', 'green', fail=True)
        self.assertFalse(f.trans.exists())
        self.assertFalse(f.log())

    def test_no_receipt_freezes_once_for_reconciliation(self):
        f = self.f
        put(f.home/'lost', '')
        self.cmd('cc-handover', 'green', '--to', 'blue', WZ_SUBMIT_WAIT='1', fail=True)
        entry = read(self.transfer)
        self.assertEqual(entry['state'], 'uncertain')
        self.assertEqual(entry['delivery'], 'uncertain')
        self.assertEqual(entry['receiver'], f.sid)
        self.assertIn('delivery uncertain', self.cmd('cc-codex', 'status'))
        self.cmd('cc-codex', 'accept', entry['token'], CODEX_THREAD_ID=f.sid, fail=True)
        self.cmd('cc-handover', 'green', '--to', 'blue', fail=True)
        self.assertEqual(f.log().count('send-text'), 2)
        self.assertEqual(f.log().count('--no-paste'), 1)

    def test_named_codex_receiver_claim(self):
        f = self.f
        self.cmd('cc-handover', 'green', '--to', 'blue')
        entry = read(self.transfer)
        token = entry['token']
        self.assertEqual(entry['delivery'], 'confirmed')
        self.assertIn('brief delivery confirmed', self.cmd('cc-codex', 'status'))
        self.assertIn('cc-codex claim ' + token, f.log())
        self.assertIn('cc-codex receipt ' + token, f.log())
        self.assertIn('Verified pending', self.cmd('cc-codex', 'check-claim', f.sid))
        f.hook('UserPromptSubmit', prompt='read the brief')
        env = dict(CODEX_THREAD_ID=f.sid)
        with f.codex_session(13, 'other') as other:
            f.hook('UserPromptSubmit', prompt='wrong receiver')
            self.cmd('cc-codex', 'claim', token, CODEX_THREAD_ID=other, fail=True)
        self.cmd('cc-codex', 'claim', token, WEZTERM_PANE='13', fail=True, **env)
        self.cmd('cc-codex', 'receipt', token, fail=True, **env)
        response = self.cmd('cc-codex', 'claim', token, **env)
        self.assertEqual(read(self.transfer)['state'], 'pending')
        event = dict(tool_name='Bash', tool_use_id='test',
                     tool_input=dict(command='cc-codex claim ' + token),
                     tool_response=response)
        for change in [dict(receiver=str(uuid.uuid4())), dict(pane='13'),
                       dict(cwd=str(f.home.parent))]:
            put(self.transfer, dict(entry, **change))
            f.hook('PostToolUse', **event)
            self.assertEqual(read(self.transfer)['state'], 'pending')
        put(self.transfer, entry)
        f.hook('PostToolUse', **event)
        self.assertIn('Accepted', self.cmd('cc-codex', 'receipt', token, **env))
        self.assertEqual(read(self.transfer)['state'], 'accepted')

    def test_mixed_gather_delivers_one_prompt(self):
        f = self.f
        extra = f.add_claude(13, 'second')
        self.cmd('cc-handover', 'green', 'second', '--to', 'blue')
        self.assertEqual(read(self.transfer), read(f.root/'transfers'/extra))
        self.assertEqual(read(self.transfer)['delivery'], 'confirmed')
        self.assertEqual(f.log().count('--no-paste'), 1)
        self.blue_accepts()
        self.assertEqual(read(f.root/'transfers'/extra)['state'], 'accepted')

    def test_claude_restarts_while_pending(self):
        self.cmd('cc-handover', 'green', '--to', 'blue')
        put(self.green, {**read(self.green), 'status': 'busy',
                         'statusUpdatedAt': int(time.time() * 1000)})
        self.assertIn('\tbusy\t', self.cmd('cc-roster', '--row', 'green'))
        self.cmd('cc-codex', 'accept', read(self.transfer)['token'],
                 CODEX_THREAD_ID=self.f.sid, fail=True)
        self.assertEqual(read(self.transfer)['state'], 'pending')

    def test_stopped_codex_restarts_while_pending(self):
        f = self.f
        f.hook('Stop', last_assistant_message='ready')
        f.hook('SessionEnd')
        self.cmd('cc-handover', f.sid, '--to', 'green')
        # Model a concurrent restart which did not use cc-spawn.
        f.hook('SessionStart')
        f.hook('UserPromptSubmit', prompt='started again')
        self.assertIn('\tbusy\t', self.cmd('cc-roster', '--row', 'blue'))
        self.cmd('cc-codex', 'accept', read(f.trans)['token'], **self.green_env, fail=True)
        self.assertEqual(read(f.trans)['state'], 'pending')

    def test_claude_source_replay_after_acceptance(self):
        self.cmd('cc-handover', 'green', '--to', 'blue')
        self.blue_accepts()
        self.green.unlink()
        self.cmd('cc-spawn', '--tab', '--resume', self.f.claude, fail=True)
        self.assertNotIn('spawn ', self.f.log())

    def test_running_claude_resume(self):
        self.assertEqual(self.cmd('cc-roster', '--pane', 'green').strip(), '12')
        self.cmd('cc-spawn', '--tab', '--resume', self.f.claude, fail=True)
        self.assertFalse(self.f.log())

    def test_cold_claude_resume(self):
        self.green.unlink()
        put(self.f.cc / 'cache/context' / self.f.claude, '80\t100000\t1\t1\n')
        self.cmd('cc-spawn', '--tab', '--resume', self.f.claude, fail=True)
        self.assertFalse(self.f.log())

    def test_codex_source_replay_after_acceptance(self):
        f = self.f
        f.hook('Stop', last_assistant_message='ready')
        self.cmd('cc-handover', 'blue', '--to', 'green')
        entry = read(f.trans)
        self.assertEqual(entry['delivery'], 'confirmed')
        self.assertEqual(f.log().count('--no-paste'), 1)
        self.assertIn('ready', Path(entry['path']).read_text())
        self.cmd('cc-codex', 'accept', entry['token'], **self.green_env)
        f.hook('SessionEnd')
        self.cmd('cc-spawn', '--codex', '--tab', '--resume', f.sid, fail=True)
        self.assertNotIn('spawn ', f.log())

    def test_cold_claude_lead_to_codex(self):
        f = self.f
        green = dict(sid=f.claude, pane=12, claude=True)
        f.coord('takeover', '--goal', 'recover', '--vacant', **green)
        f.coord('plan', 'audit', 'third', 'review logs', **green)
        self.green.unlink()
        put(f.cc / 'cache/context' / f.claude, '80\t100000\t1\t1\n')
        f.coord('takeover', '--vacant', '--goal', 'replace', fail=True)
        self.cmd('cc-handover', f.claude, '--to', 'blue')
        f.coord('takeover', fail=True)
        self.blue_accepts()
        self.assertIn('review logs', f.coord('takeover'))
        self.assertEqual(read(self.ledger)['leader'], f.sid)
        self.assertEqual(f.log().count('send-text'), 2)
        self.assertNotIn('--resume', f.log())

    def test_codex_lead_to_claude_with_open_attempt(self):
        f = self.f
        f.add_claude(13, 'worker')
        f.coord('takeover', '--vacant', '--goal', 'retain work')
        f.coord('plan', 'audit', 'worker', 'review logs')
        f.coord('dispatch', 'audit', '--adopt')
        task = read(self.ledger)['tasks']['audit']
        f.hook('Stop', last_assistant_message='keep assignment')
        self.cmd('cc-handover', 'blue', '--to', 'green')
        entry = read(f.trans)
        self.assertIn(task['attempt'], Path(entry['path']).read_text())
        self.cmd('cc-codex', 'accept', entry['token'], **self.green_env)
        green = dict(sid=f.claude, pane=12, claude=True)
        f.coord('takeover', **green)
        f.coord('update', 'old leader', fail=True)
        f.coord('dispatch', 'audit', '--existing', fail=True, **green)
        self.assertEqual(read(self.ledger)['tasks']['audit'], task)
        self.assertEqual(f.log().count('send-text'), 2)

    def test_worker_successor_stopped_before_reporting(self):
        f = self.f
        leader = dict(sid=f.add_claude(13, 'lead'), pane=13, claude=True)
        f.coord('takeover', '--goal', 'recover', '--vacant', **leader)
        f.coord('plan', 'audit', 'green', 'review logs', **leader)
        f.coord('dispatch', 'audit', '--adopt', **leader)
        self.cmd('cc-handover', 'green', '--to', 'blue')
        self.blue_accepts()
        resolve = ('resolve', 'audit', '--stopped', 'checked the worker panes')
        f.coord(*resolve, fail=True, **leader)
        self.green.unlink()
        f.hook('SessionEnd')
        panes = f.home / 'panes'
        put(panes, [p for p in read(panes) if p['pane_id'] == 13])
        self.assertEqual(self.cmd('cc-roster', '--sid', '13').strip(), leader['sid'])
        self.assertIn('needs reconciliation', f.coord('status', **leader))
        self.assertIn('[planned]', f.coord(*resolve, **leader))
        self.assertEqual(f.log().count('send-text'), 2)

    def test_cold_claude_coordinator_restore(self):
        f = self.f
        f.coord('takeover', '--goal', 'recover', '--vacant', sid=f.claude, pane=12, claude=True)
        put(f.cc / 'cache/context' / f.claude, '80\t100000\t1\t1\n')
        self.cmd('cc-restore', '--run', '100', '--save', '11=test', '12=test')
        self.green.unlink()
        self.assertIn('cold', self.cmd('cc-restore', 'resume', '--run', '100', 'green'))
        self.assertEqual(f.log().count('spawn '), 1)
        self.assertNotIn('--resume ' + f.claude, f.log())
        self.assertTrue(self.transfer.exists(), 'fresh Claude lead has no claim token')
        self.assertIn('cc-codex accept ' + read(self.transfer)['token'], f.log())

    def test_cold_codex_coordinator_restore(self):
        f = self.f
        f.coord_mux()
        f.coord('takeover', '--goal', 'recover', '--vacant')
        f.coord('plan', 'audit', 'green', 'review logs')
        f.coord('dispatch', 'audit', '--adopt')
        task = read(self.ledger)['tasks']['audit']
        f.hook('Stop', last_assistant_message='recover this queue')
        put(f.cc / 'cache/context' / f.sid, '80\t100000\t1\t1\n')
        self.cmd('cc-restore', '--run', '100', '--save', '11=test', '12=test')
        f.hook('SessionEnd')
        self.assertIn('cold', self.cmd('cc-restore', 'resume', '--run', '100', 'blue'))
        entry = read(f.trans)
        self.assertIn(task['attempt'], Path(entry['path']).read_text())
        self.assertIn('CC_FLEET_TRANSFER=' + entry['token'], f.log())
        self.assertNotIn('resume ' + f.sid, f.log())
        f.env['CC_FLEET_TRANSFER'] = entry['token']
        sid = f.extra_codex(14, 'blue')
        f.coord('takeover', sid=sid, pane=14, fail=True)
        self.cmd('cc-codex', 'accept', entry['token'], CODEX_THREAD_ID=sid, WEZTERM_PANE='14')
        f.coord('takeover', sid=sid, pane=14)
        self.assertEqual(read(self.ledger)['leader'], sid)
        self.assertEqual(read(self.ledger)['tasks']['audit'], task)
        self.assertEqual(f.log().count('spawn '), 1)
        self.assertNotIn('send-text', f.log())

    def test_restore_after_accepted_handover(self):
        f = self.f
        self.cmd('cc-restore', '--run', '100', '--save', '11=test', '12=test')
        self.cmd('cc-handover', 'green', '--to', 'blue')
        self.blue_accepts()
        self.green.unlink()
        f.hook('SessionEnd')
        self.assertIn('transfer recorded', self.cmd('cc-restore', 'resume', '--run', '100', 'green'))
        args = ('cc-restore', 'resume', '--run', '100', 'blue')
        self.cmd(*args)
        self.assertIn('restore pending', self.cmd(*args))
        self.assertEqual(f.log().count('spawn '), 1)
        self.assertIn('resume ' + f.sid, f.log())

    def test_held_codex_restore(self):
        f = self.f
        put(f.cc / 'fleet/hold' / f.sid, 'waiting for Jacob')
        self.cmd('cc-restore', '--run', '100', '--save', '11=test')
        f.hook('SessionEnd')
        self.cmd('cc-restore', 'resume', '--run', '100', '--all')
        self.assertNotIn('spawn ', f.log())


if __name__ == '__main__':
    unittest.main()
