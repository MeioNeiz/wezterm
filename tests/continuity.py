"""Worker work records, advisory hook output and project routing in a fake mux."""
import json
import subprocess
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

    def test_frozen_prompt(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='original task')
        f.hook('Stop', last_assistant_message='Ready')
        before = f.record.read_bytes()
        path = f.root/'transfers'/f.sid
        for entry, expected in [
            (dict(state='accepted', into='t3', newname='interface', pane='476'),
             'Ctrl-P and choose interface'),
            (dict(state='accepted', into='t3', newname='interface'),
             'Ctrl-P and choose interface'),
            (dict(state='accepted', pane='476'), 'accepted by pane 476'),
            (dict(state='pending', pane='476'), 'cc-codex status'),
            ('broken', 'cc-codex status'),
        ]:
            put(path, entry)
            reply = json.loads(f.hook('UserPromptSubmit', prompt='again'))
            self.assertEqual(reply['decision'], 'block')
            self.assertIn(expected, reply['reason'])
            if 'Ctrl-P' in expected:
                self.assertNotIn('476', reply['reason'])
                self.assertIn('Nothing was forwarded', reply['reason'])
            self.assertEqual(f.record.read_bytes(), before)

    def test_claude_frozen_prompt(self):
        f = self.f
        path = f.root/'transfers'/f.claude
        entry = dict(state='accepted', into='t3', pane='476', newname='',
                     receiver=f.sid, thread='thread:abc', stays=True)
        put(f.cc/'fleet/t3-threads'/(f.sid+'.json'),
            dict(thread='thread:abc', sid=f.sid, name='green-next'))
        for record, expected in [
            (entry, 'Ctrl-P and choose green-next'),
            (dict(entry, thread='thread:other', newname='blue'), 'Ctrl-P and choose blue'),
            (dict(entry, receiver=''), 'Ctrl-P'),
            (dict(entry, state='pending'), 'cc-codex status'),
        ]:
            put(path, record)
            before = path.read_bytes()
            reply = subprocess.run([fleet.REPO/'hooks/cc-hold.sh', 'prompt'], env=f.env,
                input=json.dumps(dict(session_id=f.claude, prompt='again')),
                text=True, capture_output=True)
            self.assertEqual(reply.returncode, 2)
            self.assertIn(expected, reply.stderr)
            self.assertNotIn('476', reply.stderr)
            self.assertEqual(path.read_bytes(), before)

    def test_legacy_rejected_prompt(self):
        f = self.f
        f.hook('Stop', last_assistant_message='Ready')
        # Old hooks published busy before refusing a frozen prompt.
        time.sleep(1.05)  # Acceptance is recorded in whole seconds.
        f.hook('UserPromptSubmit', prompt='again')
        before = f.record.read_bytes()
        row = json.loads(before)
        transfer = f.root/'transfers'/f.sid
        entry = dict(state='accepted', source=f.sid, pane='476', into='t3',
                     token=str(uuid.uuid4()), path='brief',
                     receiver=str(uuid.uuid4()), accepted=row['promptAt']//1000 - 1,
                     origins={f.sid: ['11', str(row['lastAt'])]})
        for change in [dict(state='pending'), dict(origins={}),
                       dict(accepted=row['promptAt']//1000 + 1), {}]:
            put(transfer, {**entry, **change})
            expected = 'busy' if change else 'frozen'
            self.assertEqual(f.cmd('cc-roster', '--row', f.sid).split('\t')[2],
                             expected)
            self.assertIn('managed blue ' + expected, f.cmd('cc-codex', 'status'))
        f.cmd('cc-codex', 'guard', '11', f.sid, 'message', fail=True)
        f.cmd('cc-codex', 'guard', '11', f.sid, 'close', fail=True)
        self.assertEqual(f.record.read_bytes(), before)
        f.hook('PostToolUse')
        self.assertEqual(f.cmd('cc-roster', '--row', f.sid).split('\t')[2], 'busy')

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

    def test_short_worker_prompt(self):
        f = self.f
        start = self.context('SessionStart')
        full = self.context('UserPromptSubmit', prompt='Status?')
        self.work('open', 'Verify the fixture')
        put(f.root/'notes'/f.sid, 'Keep the comparison paired')
        record = json.loads(f.record.read_text())
        put(f.record, dict(record, guidance='short'))
        hold = f.cc/'fleet/hold'/f.sid
        put(hold, 'wait')
        self.assertIn('on hold', self.context('UserPromptSubmit', prompt='Status?'))
        hold.unlink()
        short = self.context('UserPromptSubmit', prompt='Status?')
        rules, suffix = short.split('Last recorded work', 1)
        self.assertLess(len(rules), len(full))
        for phrase in ('status-only', 'briefly', '--workspace auto', 'ownership',
                       'cc-codex work', 'permissions', 'handover'):
            self.assertIn(phrase, rules)
        self.assertIn('Verify the fixture', suffix)
        self.assertIn('Keep the comparison paired', suffix)
        for event in ('SessionStart', 'PostCompact'):
            self.assertIn(full, self.context(event))
        self.assertIn(full, start)

    def test_repeated_worker_note(self):
        f = self.f
        note = f.root/'notes'/f.sid
        text = 'Long saved note. ' * 80
        put(note, text)

        def prompt():
            return self.context('UserPromptSubmit', prompt='Status?')

        self.assertIn(text.strip(), prompt())
        self.assertIn(text.strip(), prompt())
        put(f.record, dict(json.loads(f.record.read_text()), guidance='short'))

        def deliver():
            message = prompt()
            with f.rollout.open('a') as stream:
                payload = dict(role='developer', content=[dict(text=message)])
                print(json.dumps(dict(type='response_item', payload=payload)), file=stream)
            return message

        self.assertIn(text.strip(), prompt())
        self.assertIn(text.strip(), deliver())
        repeated = prompt()
        self.assertIn(str(note), repeated)
        self.assertNotIn('Long saved note', repeated)
        put(note, 'Changed. ' + text)
        self.assertIn('Changed.', prompt())
        for event in ('PostCompact', 'PostToolUse', 'SessionStart'):
            self.assertIn('Changed.', self.context(event))
        self.assertIn('Changed.', deliver())
        self.assertIn(str(note), prompt())
        hold = f.cc/'fleet/hold'/f.sid
        put(hold, 'wait')
        self.assertIn('on hold', prompt())
        hold.unlink()
        self.assertIn('Changed.', prompt())
        note.unlink()
        self.assertNotIn(str(note), prompt())
        put(note, 'Changed. ' + text)
        self.assertIn('Changed.', deliver())
        self.assertIn(str(note), prompt())
        with f.rollout.open('a') as stream:
            for _ in range(15):
                payload = dict(type='user_message', message='Another turn')
                print(json.dumps(dict(type='event_msg', payload=payload)), file=stream)
        self.assertIn('Changed.', prompt())
        put(note, 'On hold. ' + text)
        self.assertIn('On hold.', deliver())
        self.assertIn('On hold.', prompt())
        put(note, 'Brief note')
        self.assertIn('Brief note', deliver())
        self.assertIn('Brief note', prompt())

    def test_linked_guide_recovery(self):
        f = self.f
        main = f.home/'main checkout'
        main.mkdir()
        tree = main/'.claude/worktrees/topic'
        for args in (['init', '-q'], ['-c', 'user.name=Fixture',
                     '-c', 'user.email=test@example.org', 'commit', '--allow-empty',
                     '-qm', 'fixture'], ['worktree', 'add', '-q', '--detach', str(tree)]):
            subprocess.run(['git', *args], cwd=main, env=f.env, check=True)
        nested = tree/'src'
        nested.mkdir()
        for name in ('AGENTS.md', 'CLAUDE.md'):
            put(main/name, 'Never embed these contents')
        self.assertNotIn(str(main/'AGENTS.md'), self.context('SessionStart', cwd=nested))
        put(f.record, dict(json.loads(f.record.read_text()), guidance='short'))
        start = self.context('SessionStart', cwd=nested)
        for name in ('AGENTS.md', 'CLAUDE.md'):
            self.assertIn(str(main/name), start)
        self.assertNotIn('Never embed', start)
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=main,
                                       env=f.env, text=True)
        self.assertIn(head[:12], start)
        self.assertNotIn(str(main/'AGENTS.md'), self.context('UserPromptSubmit'))
        put(tree/'CLAUDE.md', 'Local')
        recovered = self.context('PostCompact')
        self.assertIn(str(main/'AGENTS.md'), recovered)
        self.assertNotIn(str(main/'CLAUDE.md'), recovered)
        self.assertIn(str(main/'AGENTS.md'), self.context('PostToolUse'))
        hold = f.cc/'fleet/hold'/f.sid
        put(hold, 'wait')
        held = self.context('SessionStart', cwd=nested)
        self.assertIn('on hold', held)
        self.assertNotIn(str(main/'AGENTS.md'), held)
        hold.unlink()
        subprocess.run(['git', 'add', 'AGENTS.md'], cwd=main, env=f.env, check=True)
        self.assertNotIn(str(main/'AGENTS.md'), self.context('SessionStart', cwd=nested))
        subprocess.run(['git', 'rm', '-q', '--cached', 'AGENTS.md'],
                       cwd=main, env=f.env, check=True)
        put(nested/'AGENTS.override.md', 'Local')
        self.assertNotIn(str(main/'AGENTS.md'), self.context('SessionStart', cwd=nested))
        plain = main/'.claude/worktrees/plain'
        plain.mkdir()
        self.assertNotIn(str(main/'AGENTS.md'), self.context('SessionStart', cwd=plain))
        put(plain/'.git', 'gitdir: missing')
        broken = self.context('SessionStart', cwd=plain)
        self.assertIn('cc-codex work', broken)
        self.assertNotIn(str(main/'AGENTS.md'), broken)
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
        self.assertIn('move-pane-to-new-tab --pane-id 14 --window-id 4',f.log())
        self.assertNotIn('--pane-id 11',f.log())


if __name__ == '__main__':
    unittest.main(verbosity=2)
