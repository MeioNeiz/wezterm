"""Read-only native observation in a temporary home without a registered target."""
from datetime import datetime, timezone
import json
import os
import pty
import select
import subprocess
import time
import unittest
import uuid

import fleet


class Observation(unittest.TestCase):
    def setUp(self):
        self.f = f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.sid = str(uuid.uuid4())
        self.path = f.rollout.with_name('rollout-test-'+self.sid+'.jsonl')
        self.row('session_meta',id=self.sid)
        self.row('event_msg',type='task_started',turn_id='t')
        self.row('turn_context',turn_id='t',model='tool-model',effort='high')
        self.row('event_msg',type='user_message',message='NEVER SHOW THIS')

    def row(self, kind, age=0, **payload):
        with self.path.open('a') as out:
            stamp = datetime.fromtimestamp(time.time()-age,timezone.utc).isoformat()
            print(json.dumps(dict(timestamp=stamp,type=kind,payload=payload)),file=out)

    def observe(self):
        result = self.f.cmd('cc-codex','observe',self.sid)
        self.assertNotIn('NEVER SHOW THIS',result)
        self.assertFalse((self.f.root/'records'/(self.sid+'.json')).exists())
        self.assertFalse(self.f.log())
        return result

    def test_mux_timeout_closes_descendant_pipes(self):
        f = self.f
        cli = f.bin/'wezterm'
        fleet.put(cli,'''#!/bin/bash
(trap '' TERM; echo ready >&2; sleep 5) | cat
''')
        cli.chmod(0o755)
        # A surviving descendant holds stdout and stderr for five seconds.
        result = subprocess.run([fleet.REPO/'bin/wzcli','list','--format','json'],
                                env=dict(f.env,WZCLI_TIMEOUT='0.3'),cwd=f.home,
                                capture_output=True,text=True,timeout=2)
        self.assertIn('ready',result.stderr)
        self.assertEqual(result.returncode,124)

    def test_failed_mux_does_not_prune_board(self):
        f = self.f
        f.cmd('cc-board','--tsv','--all')
        tail = f.cc/'cache/board-tails/tail.11'
        original = tail.read_bytes()
        for body in ['echo "[]"; exit 1','echo broken','echo "[{}]"','exit 0']:
            fleet.put(f.bin/'wzcli','#!/bin/bash\n'+body+'\n')
            (f.bin/'wzcli').chmod(0o755)
            f.cmd('cc-board','--tsv','--all',fail=True)
            self.assertEqual(tail.read_bytes(),original)

    def test_partial_discovery_cannot_replace_good_rows(self):
        f = self.f
        f.cmd('cc-fleet','--fresh','--tsv')
        cache = f.cc/'cache/fleet-rows'
        original = cache.read_bytes()
        mux = f.bin/'wzcli'
        saved = mux.read_bytes()
        fleet.put(mux,'#!/bin/bash\nexit 124\n')
        self.assertIn('blue',f.cmd('cc-fleet','--fresh','--tsv'))
        self.assertEqual(original,cache.read_bytes())
        mux.write_bytes(saved)
        roster = f.bin/'cc-roster'
        roster.unlink()  # remove only the fixture symlink
        fleet.put(roster,'#!/bin/bash\nexit 1\n')
        roster.chmod(0o755)
        os.utime(cache,(1,1))
        f.cmd('cc-peers','--tsv',fail=True)
        f.cmd('cc-fleet','--fresh','--json',fail=True)
        f.cmd('cc-board','--tsv','--all',fail=True)
        self.assertEqual(original,cache.read_bytes())
        self.assertFalse(f.log())

    def test_board_rebuilds_abandoned_rows_before_first_read(self):
        f = self.f
        f.cmd('cc-fleet','--fresh','--tsv')
        cache = f.cc/'cache/fleet-rows'
        old = cache.read_bytes()
        cache.with_suffix('.lock').mkdir()
        with f.codex_session(13,'new-worker'):
            f.hook('UserPromptSubmit',prompt='observe')
            f.tokens(42000)
            f.hook('PostToolUse')
            f.cmd('cc-roster','--digest')
            for cmd in [('cc-board','--tsv','--all'), ('cc-fleet','--tsv','--stale-ok')]:
                cache.write_bytes(old)
                stamp = int(time.time()) - 5400
                os.utime(cache,(stamp,stamp))
                rows = f.cmd(*cmd)
                self.assertIn('\t13\tnew-worker\tbusy\t',rows)
                if cmd[0] == 'cc-board':
                    row = next(x.split('\t') for x in rows.splitlines() if 'new-worker' in x)
                    self.assertEqual(row[6],'42')
                self.assertIn(f.sid,cache.read_text())
        self.assertFalse(f.log())

    def test_warm_rows_follow_registry_changes(self):
        f = self.f
        f.cmd('cc-fleet','--fresh','--tsv')
        with f.codex_session(13,'new-worker'):
            f.hook('UserPromptSubmit',prompt='observe')
            for event, expected in [(None,'busy'), ('PermissionRequest','waiting'),
                                    ('Interrupt','errored'), ('Stop','idle'), ('SessionEnd',None)]:
                if event:
                    f.hook(event)
                f.cmd('cc-roster','--digest')
                rows = f.cmd('cc-fleet','--json')
                matches = [r['state'] for r in json.loads(rows) if r['pane']=='13']
                self.assertEqual(matches,[expected] if expected else [])
                board = f.cmd('cc-board','--tsv','--all')
                matches = [r.split('\t')[3] for r in board.splitlines() if r.split('\t')[1]=='13']
                self.assertEqual(matches,['asking' if expected=='waiting' else expected] if expected else [])
        self.assertFalse(f.log())

    def test_open_board_picks_up_new_worker_on_first_refresh(self):
        f = self.f
        pid, fd = pty.fork()
        if not pid:
            os.chdir(f.home)
            os.execve(f.bin/'cc-board',['cc-board','--all','--rows'],
                      dict(f.env, CC_BOARD_SIZE='24x150'))

        def until(marker):
            buf = b''
            deadline = time.monotonic() + 5
            while marker not in buf and time.monotonic() < deadline:
                if select.select([fd],[],[],.2)[0]:
                    buf += os.read(fd,65536)
            self.assertIn(marker,buf,buf[-500:])

        try:
            until(b'Codex')
            with f.codex_session(13,'new-worker'):
                f.hook('UserPromptSubmit',prompt='observe')
                f.cmd('cc-roster','--digest')
                os.write(fd,b'r')
                until(b'new-worker')
        finally:
            os.write(fd,b'q')
            try:
                until(b'\x1b[?1049l')
            finally:
                os.close(fd)
                os.waitpid(pid,0)
        self.assertFalse(f.log())

    def test_host_distinguishes_reaped_registration_and_reused_pane(self):
        f = self.f
        path = f.root/'live/11.json'
        old = json.loads(path.read_text())
        fleet.put(path,dict(old,birth='0'))
        self.assertIn('Pane 11 inactive, previous Codex registration ignored',f.cmd('cc-codex','status'))
        digest = f.cc/'cache/fleet-digest'
        fleet.put(digest,f'#{int(time.time())}\n#picker\t11\tinteractive\tother\ttest\t12\t123\n')
        status = f.cmd('cc-codex','status')
        self.assertIn('Pane 11 unregistered other',status)
        self.assertEqual(status.count('Pane 11 '),1)
        panes = f.home/'panes'
        fleet.put(panes,[p for p in json.loads(panes.read_text()) if p['pane_id']!=11])
        self.assertIn('Pane 11 closed, previous Codex registration ignored',f.cmd('cc-codex','status'))
        fleet.put(path,old)
        self.assertIn('Pane 11 missing from host mux',f.cmd('cc-codex','status'))
        self.assertFalse(f.log())

    def test_transfer_has_distinct_source_and_receiver_states(self):
        f = self.f
        f.hook('Stop',last_assistant_message='Verify the remaining checks')
        receiver = f.extra_codex(13,'next')
        f.cmd('cc-handover','blue','--to','next')
        status = f.cmd('cc-codex','status')
        self.assertIn('source frozen, transfer pending to pane 13',status)
        self.assertIn('awaiting handover acceptance, brief pasted without Enter',status)
        token = json.loads(f.trans.read_text())['token']
        f.cmd('cc-codex','accept',token,WEZTERM_PANE='13',CODEX_THREAD_ID=receiver)
        fleet.put(f.cc/'fleet/hold'/receiver,'')
        status = f.cmd('cc-codex','status')
        self.assertIn('source frozen, transfer accepted to pane 13',status)
        self.assertNotIn('awaiting handover acceptance',status)
        self.assertIn('on hold',status)
        self.assertEqual(f.log().count('send-text'),1)

    def test_guard_and_diagnosis_agree_on_cold(self):
        f = self.f
        f.hook('Stop', last_assistant_message='finished')
        path = f.cc/'cache/context'/f.sid
        fleet.put(path,'10 1000 1 100')
        self.assertIn('cold, fresh handover required',f.cmd('cc-codex','status'))
        f.cmd('cc-codex','guard','11',f.sid,'to',fail=True)
        fleet.put(path,'10 1000 1 '+str(int(time.time())+60))
        self.assertNotIn('cold, fresh handover required',f.cmd('cc-codex','status'))
        f.cmd('cc-codex','guard','11',f.sid,'to')
        path.unlink()
        old = json.loads(f.record.read_text())
        fleet.put(f.record, {**old,'statusUpdatedAt':int((time.time()-3601)*1000)})
        self.assertIn('cold, fresh handover required',f.cmd('cc-codex','status'))

    def test_caller_without_registration(self):
        self.f.cmd('cc-roster','--digest')
        status = self.f.cmd('cc-codex','status', CODEX_THREAD_ID=self.sid)
        self.assertIn('Issuing thread has no fleet registration', status)
        self.assertIn('No coordinator authority',self.f.coord('status',sid=self.sid,pane=13))
        self.f.coord('takeover','--vacant','--goal','wrong owner',sid=self.sid,pane=13,fail=True)
        self.assertFalse(self.f.log())

    def test_turn_and_terminal_states(self):
        self.row('event_msg',type='token_count',info=dict(model_context_window=1000,
                 total_token_usage=dict(total_tokens=999999),last_token_usage=dict(total_tokens=255)))
        self.assertIn('last 25% (255/1,000)',self.observe())
        self.row('event_msg',type='task_complete',turn_id='old')
        self.assertIn('turn started',self.observe())
        self.row('event_msg',type='task_complete',turn_id='t')
        self.assertIn('turn completed',self.observe())
        self.row('event_msg',type='task_started',turn_id='b')
        self.assertIn('no fresh measurement',self.observe())
        self.row('event_msg',type='turn_aborted',turn_id='b')
        self.assertIn('turn interrupted',self.observe())
        self.assertIn('unregistered',self.observe())

    def test_native_compaction_sequence(self):
        # Numeric replay of the two markers and intervening estimate in CLI 0.179.
        def request(tokens):
            self.row('token_usage_record',thread_id=self.sid,turn_id='t',model='tool-model',
                     usage=dict(total_tokens=tokens))
        def count(tokens):
            self.row('event_msg',type='token_count',info=dict(model_context_window=258400,
                     last_token_usage=dict(total_tokens=tokens)))
        request(245076)
        count(245076)
        self.assertIn('245,076/258,400',self.observe())
        request(248856)
        self.row('compacted')
        count(26434)
        self.assertIn('no fresh measurement',self.observe())
        self.row('event_msg',type='item_completed',item=dict(type='ContextCompaction'))
        self.assertIn('no fresh measurement',self.observe())
        request(20322)
        count(20322)
        self.assertIn('20,322/258,400',self.observe())

    def test_expiry_compaction_and_identity(self):
        self.row('event_msg',age=800,type='token_count',info=dict(model_context_window=1000,
                 last_token_usage=dict(total_tokens=100)))
        self.assertIn('stale open turn, activity unknown',self.observe())
        self.assertIn('no fresh measurement',self.observe())
        self.row('event_msg',type='token_count',info=dict(model_context_window=1000,
                 last_token_usage=dict(total_tokens=200)))
        self.row('compacted')
        self.assertIn('no fresh measurement',self.observe())
        fleet.put(self.path,json.dumps(dict(type='session_meta',payload=dict(id=self.f.sid)))+'\n')
        self.f.cmd('cc-codex','observe',self.sid,fail=True)
        self.f.cmd('cc-codex','observe','../bad',fail=True)


if __name__ == '__main__':
    unittest.main()
