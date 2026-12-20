"""An explicit receiver claim and host receipt in the isolated fleet."""
import json
import os
import time
import unittest
import uuid

import fleet
from fleet import put


class Receiver(unittest.TestCase):
    def setUp(self):
        f = self.f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.hook('Stop',last_assistant_message='Review remaining')
        f.cmd('cc-handover','blue','--new','--tab')
        self.entry = json.loads(f.trans.read_text())
        self.token = self.entry['token']
        self.original = f.log()
        f.env['CC_FLEET_TRANSFER'] = self.token
        session = f.codex_session(14,'blue-next')
        self.sid = session.__enter__()
        self.addCleanup(session.__exit__,None,None,None)
        f.hook('UserPromptSubmit',prompt='Read the brief, then accept')
        self.env = dict(CODEX_THREAD_ID=self.sid)

    def declare(self):
        return self.f.cmd('cc-codex','claim',self.token,**self.env)

    def event(self, response, **changes):
        event = dict(tool_name='Bash',tool_use_id='use-1',
                     tool_input=dict(command='cc-codex claim '+self.token),
                     tool_response=response)
        return self.f.hook('PostToolUse',**{**event,**changes})

    def state(self):
        self.assertEqual(self.f.log(),self.original)
        return json.loads(self.f.trans.read_text())['state']

    def test_named_claim_requires_separate_receipt(self):
        f = self.f
        self.assertIn('cc-codex claim '+self.token,self.original)
        self.assertIn('cc-codex receipt '+self.token,self.original)
        f.cmd('cc-codex','receipt',self.token,fail=True,**self.env)
        response = self.declare()
        self.assertEqual(self.state(),'pending')
        reply = self.event(response)
        self.assertIn('receipt',reply)
        self.assertEqual(self.state(),'accepted')
        self.assertEqual(json.loads(f.trans.read_text())['receiver'],self.sid)
        self.assertIn('Accepted',f.cmd('cc-codex','receipt',self.token,**self.env))
        self.event(response)
        self.assertEqual(len((f.cc/'fleet/succession').read_text().splitlines()),1)

    @unittest.skipIf(os.getuid() == 0, 'filesystem permissions require non-root')
    def test_read_only_receiver(self):
        f = self.f
        lock = f.root/'transfer.lock'
        lock.chmod(0o400)
        try:
            f.cmd('cc-codex','accept',self.token,fail=True,**self.env)
            response = self.declare()
            self.assertEqual(self.state(),'pending')
        finally:
            lock.chmod(0o600)
        self.event(dict(output=response))
        self.assertEqual(self.state(),'accepted')
        lock.chmod(0o400)
        self.assertIn('Accepted',f.cmd('cc-codex','receipt',self.token,**self.env))

    def test_interrupt_before_delivery(self):
        response = self.declare()
        self.f.hook('Interrupt')
        self.f.hook('PostToolUse')
        self.event(response)
        self.assertEqual(self.state(),'pending')

    def test_never_infer_from_text_or_other_tools(self):
        f = self.f
        response = self.declare()
        for kwargs in [dict(tool_name='apply_patch'),dict(tool_input=dict(command='echo cc-codex claim '+self.token)),
                       dict(tool_input=dict(command='cc-codex claim '+str(uuid.uuid4()))),
                       dict(agent_id='nested'),dict(tool_response='failed'),
                       dict(tool_response={'output':response,'exit_code':1})]:
            self.event(response,**kwargs)
            self.assertEqual(self.state(),'pending')
        f.hook('Stop',last_assistant_message=response)
        self.assertEqual(self.state(),'pending')

    def test_recheck_holds_and_source(self):
        f = self.f
        response = self.declare()
        for sid in (self.sid,self.entry['source']):
            hold = f.cc/'fleet/hold'/sid
            put(hold,'pause')
            self.event(response)
            self.assertEqual(self.state(),'pending')
            hold.unlink()
        old = json.loads(f.record.read_text())
        put(f.record,dict(old,statusUpdatedAt=old['statusUpdatedAt']+1))
        self.event(response)
        self.assertEqual(self.state(),'pending')

    def test_wrong_receiver_and_stale_turn(self):
        f = self.f
        f.cmd('cc-codex','claim',self.token,fail=True,CODEX_THREAD_ID=self.entry['source'])
        response = self.declare()
        f.hook('UserPromptSubmit',prompt='Stop here')
        self.event(response)
        self.assertEqual(self.state(),'pending')

    def restore(self, source='resume'):
        f = self.f
        f.hook('SessionEnd')
        f.env.pop('CC_FLEET_TRANSFER')
        f.env['WEZTERM_PANE'] = '13'
        _, f.pipe = f.terminal('codex')
        f.hook('SessionStart',source=source)
        f.hook('UserPromptSubmit',prompt='Verify the original assignment and claim')

    def test_restored_receiver_must_claim_again(self):
        f = self.f
        old = self.declare()
        self.restore()
        self.event(old)
        self.assertEqual(self.state(),'pending')
        self.assertEqual(json.loads(f.trans.read_text())['pane'],'14')
        self.assertIn('awaiting handover acceptance',f.cmd('cc-codex','status'))
        self.event(self.declare())
        self.assertEqual(self.state(),'accepted')
        self.assertEqual(json.loads(f.trans.read_text())['pane'],'13')
        self.assertIn('Accepted',f.cmd('cc-codex','receipt',self.token,**self.env))

    def test_changed_pane_without_native_resume(self):
        self.restore(source='startup')
        self.f.cmd('cc-codex','claim',self.token,fail=True,**self.env)
        self.assertEqual(self.state(),'pending')

    def test_cold_record_cannot_follow_a_changed_pane(self):
        f = self.f
        record = f.root/'records'/(self.sid+'.json')
        put(record,dict(json.loads(record.read_text()),statusUpdatedAt=1))
        self.restore()
        f.cmd('cc-codex','claim',self.token,fail=True,**self.env)
        self.assertEqual(self.state(),'pending')

    def test_reused_pane_does_not_confer_ownership(self):
        f = self.f
        response = self.declare()
        put(f.cc/'wezterm-sessions'/'14',str(uuid.uuid4()))
        self.event(response)
        f.cmd('cc-codex','receipt',self.token,fail=True,**self.env)
        self.assertEqual(self.state(),'pending')

    def test_changed_worktree_after_declaration(self):
        f = self.f
        response = self.declare()
        put(f.trans,dict(self.entry,cwd=str(f.home/'another-project')))
        self.event(response)
        self.assertEqual(self.state(),'pending')

    def test_mux_unavailable_at_claim(self):
        f = self.f
        response = self.declare()
        (f.home/'panes').unlink()
        self.event(response)
        self.assertEqual(self.state(),'pending')

    def alias(self):
        f = self.f
        path = f.home/'Project'
        path.symlink_to(f.home, target_is_directory=True)
        self.entry['cwd'] = str(path)
        put(f.trans,self.entry)
        record = f.root/'records'/(self.sid+'.json')
        put(record,dict(json.loads(record.read_text()),cwd=str(path)))
        return record

    def test_same_directory_resume(self):
        self.alias()
        self.restore()
        self.event(self.declare())
        self.assertEqual(self.state(),'accepted')

    def legacy(self, command='resume'):
        # Model the old hook losing claimPane on a case-only rename. The
        # two paths refer to one directory without requiring a DrvFS mount.
        f = self.f
        record = self.alias()
        (f.home/'project').symlink_to(f.home, target_is_directory=True)
        f.hook('SessionEnd')
        f.env.pop('CC_FLEET_TRANSFER')
        f.env['WEZTERM_PANE'] = '13'
        _, f.pipe = f.terminal('codex', native_args=['--no-daemon',command,self.sid])
        f.hook('SessionStart',source='resume')
        f.hook('UserPromptSubmit',prompt='Check recovery')
        now = int(time.time())
        self.entry['created'] = now-120
        put(f.trans,self.entry)
        put(record,dict(json.loads(record.read_text()),claimPane=None,
                        cwd=str(f.home/'project')))
        self.snapshot = f.cc/'fleet/restore'/f'{now-180}.tsv'
        self.saved = f'#{now-60}\n{self.sid}\tblue-next\tcodex\ttest\t14\t{self.entry["cwd"]}\t{now+600}\tidle\t-\n'
        put(self.snapshot,self.saved)
        return record

    def test_existing_case_resume(self):
        f = self.f
        record = self.legacy()
        before = [p.read_bytes() for p in (record,f.trans)]
        self.assertIn('awaiting handover acceptance',f.cmd('cc-codex','status'))
        self.assertIn('pending',f.cmd('cc-codex','check-claim',self.sid))
        response = self.declare()
        self.assertEqual(before,[p.read_bytes() for p in (record,f.trans)])
        self.event(response)
        self.assertEqual(self.state(),'accepted')
        self.assertIn('Accepted',f.cmd('cc-codex','receipt',self.token,**self.env))

    def test_missing_or_stale_evidence(self):
        f = self.f
        self.legacy()
        for bad in ('',self.saved.replace(self.sid,str(uuid.uuid4())),
                    self.saved.replace('\t14\t','\t12\t'),
                    self.saved.replace('\tcodex\t','\tclaude\t'),
                    self.saved.replace('\tidle\t','\tbusy\t'),
                    self.saved.replace(self.saved.split('\t')[6],'1')):
            put(self.snapshot,bad)
            f.cmd('cc-codex','check-claim',self.sid,fail=True)
            f.cmd('cc-codex','claim',self.token,fail=True,**self.env)
        self.assertEqual(self.state(),'pending')

    def test_snapshot_does_not_authorise_fork(self):
        self.legacy('fork')
        self.f.cmd('cc-codex','check-claim',self.sid,fail=True)
        self.assertEqual(self.state(),'pending')

    def test_legacy_evidence_rechecked_before_acceptance(self):
        f = self.f
        self.legacy()
        response = self.declare()
        put(self.snapshot,self.saved+self.saved.split('\n',1)[1])
        self.event(response)
        self.assertEqual(self.state(),'pending')

    def test_saved_launch_cannot_override_rejection_or_hold(self):
        f = self.f
        record = self.legacy()
        hold = f.cc/'fleet/hold'/self.sid
        put(hold,'pause')
        f.cmd('cc-codex','check-claim',self.sid,fail=True)
        hold.unlink()
        put(record,dict(json.loads(record.read_text()),claimRejected=True))
        f.cmd('cc-codex','check-claim',self.sid,fail=True)
        f.cmd('cc-codex','claim',self.token,fail=True,**self.env)
        self.assertEqual(self.state(),'pending')

    def test_case_sensitive_sibling_is_different(self):
        f = self.f
        self.legacy()
        (f.home/'Project').unlink()
        (f.home/'Project').mkdir()
        f.cmd('cc-codex','check-claim',self.sid,fail=True)
        f.cmd('cc-codex','claim',self.token,fail=True,**self.env)
        self.assertEqual(self.state(),'pending')


if __name__ == '__main__':
    unittest.main(verbosity=2)
