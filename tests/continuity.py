"""Worker work records, advisory hook output and project routing in a fake mux."""
import json
import time
import unittest
import uuid

import fleet
from fleet import put


class Continuity(unittest.TestCase):
    def setUp(self):
        f = self.f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.checkpoint = f.root/'checkpoints'/(f.sid+'.md')

    def work(self, *args, fail=False):
        code, out, err = json.loads(self.f.hook('fixture', work_args=args))
        self.assertEqual(bool(code), fail, (out, err))

    def context(self, event, **kwargs):
        output = json.loads(self.f.hook(event, **kwargs))
        self.assertEqual(set(output), {'hookSpecificOutput'})
        details = output['hookSpecificOutput']
        self.assertEqual(details['hookEventName'], event)
        return details['additionalContext']

    def test_open_is_visible_without_restarting(self):
        f = self.f
        first = self.context('UserPromptSubmit', prompt='Where did we get to?')
        self.assertIn('status-only', first)
        self.assertNotIn('work', json.loads(f.record.read_text()))
        self.context('UserPromptSubmit', prompt='Make small improvements and research them')
        self.work('open', 'Fix display, then test and review')
        self.assertIn('Fix display', self.checkpoint.read_text())
        self.assertIn('work open', f.cmd('cc-codex','status'))
        progress = self.context('UserPromptSubmit', prompt='How is it going?')
        self.assertIn('briefly', progress)
        self.assertIn('test and review', progress)
        self.assertEqual(f.hook('Stop',last_assistant_message='Here is the plan.'), '')
        self.assertIn('idle',f.cmd('cc-roster','--row','blue'))
        self.assertIn('work open',f.cmd('cc-codex','status'))
        for _ in range(50):
            if (f.home/'notifications').exists():
                break
            time.sleep(.02)
        notice = (f.home/'notifications').read_text()
        self.assertIn('work open',notice)
        self.assertNotIn('Fix display',notice)
        self.assertFalse(f.log())
        self.assertFalse((f.root/'continuations'/f.sid).exists())

    def test_recovery_and_closure(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='Implement and check')
        self.work('open','Run checks')
        f.cmd('cc-codex','note','Keep release paused',CODEX_THREAD_ID=f.sid)
        f.tokens(75000)
        self.assertIn('native compaction', self.context('PostToolUse'))
        f.hook('PreCompact')
        self.assertIn('Run checks',self.checkpoint.with_suffix('.before.md').read_text())
        self.assertIn('Run checks', self.context('PostCompact'))
        self.assertIn('Run checks', self.context('PostToolUse'))
        f.hook('SessionEnd')
        resume = self.context('SessionStart', source='resume')
        self.assertIn('Run checks',resume)
        self.assertIn('Keep release paused',resume)
        f.hook('UserPromptSubmit',prompt='Continue')
        self.work('blocked','Need decision on scope')
        self.assertIn('work blocked',f.cmd('cc-codex','status'))
        self.assertIn('Need decision',self.context('UserPromptSubmit',prompt='Status only'))
        self.work('open','Check approved subset')
        self.work('done','',fail=True)
        self.work('done','Two tests passed and diff reviewed')
        self.assertIn('Two tests passed',self.checkpoint.read_text())
        self.assertEqual(f.hook('Stop',last_assistant_message='Done'), '')
        self.assertIn('work done',f.cmd('cc-codex','status'))
        self.assertNotIn('Check approved subset',self.context('UserPromptSubmit',prompt='New question'))
        self.assertFalse(f.log())

    def test_interrupt_and_boundaries(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='Check layout')
        self.work('open','Review layout')
        self.assertEqual(f.hook('Interrupt'), '')
        self.assertIn('work paused',f.cmd('cc-codex','status'))
        self.assertIn('paused',self.context('UserPromptSubmit',prompt='Stop here'))
        self.assertIn('work paused',f.cmd('cc-codex','status'))
        # A process outside the registered PTY cannot edit work even with the UUID.
        f.cmd('cc-codex','work','open','replace',CODEX_THREAD_ID=f.sid,fail=True)
        hold = f.cc/'fleet/hold'/f.sid
        put(hold,'wait')
        self.work('open','ignore hold',fail=True)
        held = self.context('UserPromptSubmit',prompt='Status?')
        self.assertIn('on hold',held)
        self.assertNotIn('work open',held)
        hold.unlink()
        put(f.trans,dict(state='pending'))
        self.work('open','ignore transfer',fail=True)
        self.assertEqual(json.loads(f.hook('UserPromptSubmit',prompt='Work'))['decision'],'block')
        self.assertNotIn('work open',self.context('SessionStart'))
        self.assertFalse(f.log())

    def test_new_thread_does_not_inherit(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='Review')
        self.work('open','Only for blue')
        f.hook('SessionEnd')
        f.sid = str(uuid.uuid4())
        f.rollout = f.rollout.with_name('rollout-test-'+f.sid+'.jsonl')
        put(f.rollout, json.dumps(dict(type='session_meta',payload=dict(id=f.sid)))+'\n')
        fresh = self.context('SessionStart',source='fork')
        self.assertNotIn('Only for blue',fresh)
        self.assertIn('cc-codex work',fresh)
        self.assertNotIn('work open',f.cmd('cc-codex','status'))

    def test_changed_directory_pauses_open_work(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='Verify changes')
        self.work('open','Check first checkout')
        f.hook('SessionEnd')
        state = json.loads(f.record.read_text())
        put(f.record,dict(state,cwd=str(f.home/'old')))
        resumed = self.context('SessionStart',source='resume')
        self.assertIn('work paused',resumed)
        self.assertIn('Check first checkout',resumed)
        self.assertFalse(f.log())

    def test_permission_and_explicit_pause(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='Check UI')
        self.work('open','Review UI')
        f.hook('PermissionRequest',tool_name='Bash')
        self.work('done','Premature',fail=True)
        self.assertIn('waiting',f.cmd('cc-roster','--row','blue'))
        self.assertIn('work open',f.cmd('cc-codex','status'))
        f.hook('UserPromptSubmit',prompt='Pause the changes')
        self.work('paused','Await direction')
        self.assertEqual(f.hook('Stop',last_assistant_message='Paused.'),'')
        self.assertIn('work paused',self.context('UserPromptSubmit',prompt='Status only'))
        self.assertFalse(f.log())

    def test_transfer_receiver_and_nested_session(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='Read brief')
        token = str(uuid.uuid4())
        put(f.record,dict(json.loads(f.record.read_text()),inherited=token))
        self.work('open','No claim',fail=True)
        other = f.root/'transfers'/f.claude
        pending = dict(receiver='',state='pending',token=token,provider='codex',pane='11',
                       path=str(f.root/'briefs'/(token+'.md')))
        for mismatch in (dict(pane='12'),dict(token=str(uuid.uuid4())),dict(provider='claude')):
            put(other,{**pending,**mismatch})
            self.assertNotIn('awaiting handover acceptance',f.cmd('cc-codex','status'))
        put(other,pending)
        self.assertIn('awaiting handover acceptance',f.cmd('cc-codex','status'))
        advice = self.context('UserPromptSubmit',prompt='Read the brief')
        self.assertIn('awaiting acceptance',advice)
        self.assertNotIn('work open',advice)
        put(other,dict(pending,receiver=f.sid))
        self.work('open','Too early',fail=True)
        put(other,dict(pending,receiver=f.sid,state='accepted'))
        self.assertNotIn('awaiting handover acceptance',f.cmd('cc-codex','status'))
        self.work('open','Check accepted task')
        put(other,'{')
        self.assertIn('awaiting acceptance or verification',self.context('PostCompact'))
        self.work('open','Unverified',fail=True)
        self.assertEqual(f.hook('UserPromptSubmit',agent_id='nested',prompt='replace'),'')
        self.assertIn('Check accepted task',self.checkpoint.read_text())
        self.assertFalse(f.log())

    def test_project_workspace_example(self):
        f = self.f
        self.assertIn('--workspace auto',self.context('SessionStart'))
        target = f.home/'tools'
        target.mkdir()
        panes = json.loads((f.home/'panes').read_text())
        panes[-1].update(workspace='tools',window_id=4,cwd=target.as_uri())
        put(f.home/'panes',panes)
        args = ('cc-spawn','--codex','--managed','--name','tools-topic','--cwd',str(target))
        self.assertIn('tab beside the tab of pane 11 in workspace tools', f.cmd(*args,'--workspace','auto','--dry-run'))
        self.assertFalse(f.log())
        f.cmd(*args,'--workspace','auto')
        self.assertIn('spawn --window-id 4',f.log())
        self.assertNotIn('--pane-id 11',f.log())


if __name__ == '__main__':
    unittest.main(verbosity=2)
