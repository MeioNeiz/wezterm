"""End-to-end loop in a temporary project. Real disposable PTYs, simulated mux."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time
import unittest

import fleet
from fleet import put


def read(path):
    return json.loads(path.read_text())


class Loop(unittest.TestCase):
    def setUp(self):
        f = self.f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.coord_mux()
        self.path = f.home/'docs/notes/.fleet-coordinator.json'
        self.green = dict(sid=f.claude, pane=12, claude=True)
        self.coord = f.coord
        self.coord('takeover', '--vacant', '--goal', 'verify temporary fixtures')

    def tick(self, *args, fail=False):
        return self.f.cmd('cc-codex','coord','watch','--once','--wake',*args,
                          WEZTERM_PANE='13', fail=fail)

    def task(self):
        return read(self.path)['tasks']['audit']

    def wakes(self):
        return self.f.log().count('Continue the authorised coordinator queue')

    def test_brief_ledger(self):
        f = self.f
        state = read(self.path)
        state['updates'] = ['Old update ' * 600, 'Last recorded pause']
        state['decisions'] = {'scope': 'Confirm ownership?'}
        state['steps'] = {'build': dict(state='blocked', text='Await approval')}
        def task(status):
            return dict(state=status, owner='worker', work='Inspect fixture',
                        history=['Old reply ' * 500])
        state['tasks'] = {f'task-{i}': task('progress') for i in range(600)}
        state['tasks']['check'] = task('uncertain')
        state['tasks']['closed'] = task('verified')
        put(self.path, state)
        before = self.path.read_bytes()

        def prompt():
            reply = json.loads(f.hook('UserPromptSubmit', prompt='Status?'))
            return reply['hookSpecificOutput']['additionalContext']

        baseline = prompt()
        self.assertNotIn('Confirm ownership?', baseline)
        put(f.record, dict(read(f.record), guidance='short'))
        short = prompt()
        self.assertIn('Confirm ownership?', short)
        self.assertIn('Last recorded pause', short)
        self.assertIn('Await approval', short)
        self.assertIn('check', short)
        self.assertNotIn('Old reply', short)
        self.assertLessEqual(len(short), len(baseline))
        brief = self.coord('status', '--brief')
        self.assertIn(brief.strip(), short)
        self.assertIn('progress (600)', brief)
        self.assertIn('task-599 (worker)', brief)
        self.assertIn('uncertain (1) check (worker)', brief)
        self.assertIn('Updates (2) Last recorded pause [1 omitted]', brief)
        self.assertIn('uncertain', brief)
        self.assertIn('omitted', brief)
        self.assertIn('cc-codex coord status', brief)
        self.assertLessEqual(len(brief), 5000)
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse(f.log())

    def test_brief_never_splits_a_decision(self):
        state = read(self.path)
        state['decisions'] = {'large': 'Stop ' * 500, 'latest': 'Which scope?'}
        state['tasks'] = {'orphan': dict(state='unexpected', owner='worker')}
        put(self.path, state)
        brief = self.coord('status', '--brief')
        self.assertIn('Decisions pending (2) [latest] Which scope? [1 omitted]', brief)
        self.assertNotIn('Stop ', brief)
        self.assertIn('Unknown state (1) orphan (worker)', brief)

    def test_new_resolves_before_reservation(self):
        f = self.f
        self.coord('plan', 'audit', 'worker', 'inspect fixture')
        before = self.path.read_bytes()
        self.coord('dispatch', 'audit', '--new', fail=True)
        self.assertEqual(self.path.read_bytes(), before)
        for name, response in [('codex', 'Logged in using fixture'),
                               ('claude', '{"loggedIn":true}')]:
            cli = f.bin/name
            put(cli, f"#!/bin/sh\necho '{response}'\n")
            cli.chmod(0o700)
        preview = self.coord('dispatch', 'audit', '--new', 'auto', '--dry-run')
        self.assertIn('--codex', preview)
        self.assertEqual(self.path.read_bytes(), before)
        (f.bin/'codex').unlink()
        self.coord('dispatch', 'audit', '--new')
        self.assertEqual(self.task()['provider'], 'claude')
        self.assertTrue(self.task()['sid'])
        self.assertEqual(f.log().count('spawn '), 1)

    def test_failure_reassignment_and_successor(self):
        f = self.f
        put(f.home/'.config/wezterm/codex-full-access','')
        self.coord('decision','scope','Approve a different fixture?')
        self.coord('decision','scope','duplicate',fail=True)
        self.coord('plan','audit','worker','inspect fixture')
        self.coord('dispatch','audit','--new','codex')
        self.assertIn('move-pane-to-new-tab --pane-id 14 --window-id 1', f.log())
        self.assertNotIn('--sandbox', f.log())
        self.assertNotIn('--ask-for-approval', f.log())
        first = self.task()['attempt']
        worker = dict(sid=f.extra_codex(14,'worker'), pane=14)
        self.coord('result','audit',first,'progress','two files found',**worker)
        f.hook('UserPromptSubmit',prompt='monitor')
        self.coord('result','audit',first,'failed','fixture missing',**worker)
        self.tick(fail=True)
        f.hook('Stop',last_assistant_message='waiting')
        self.assertIn('review failure',self.tick())
        self.assertIn('no new action',self.tick())
        self.assertEqual(self.wakes(),1)
        put(f.cc/'fleet/hold'/worker['sid'],'private')
        self.coord('resolve','audit','--owner','green','fixture recovered',fail=True)
        (f.cc/'fleet/hold'/worker['sid']).unlink()
        self.coord('resolve','audit','--owner','green','fixture recovered')
        self.coord('dispatch','audit','--existing')
        second = self.task()['attempt']
        self.assertNotEqual(first,second)
        self.coord('result','audit',first,'done','late',**worker,fail=True)
        self.coord('result','audit',second,'progress','checking replacement',**self.green)
        panes = read(f.home/'panes')
        put(f.home/'panes',panes+[{**panes[0],'pane_id':15}])
        new = dict(sid=f.extra_codex(15,'blue-next'),pane=15)
        f.cmd('cc-handover','blue','--to','blue-next')
        token = read(f.trans)['token']
        self.tick(fail=True)
        self.coord('takeover',**new,fail=True)
        f.cmd('cc-codex','accept',token,CODEX_THREAD_ID=new['sid'],WEZTERM_PANE='15')
        self.tick(fail=True)
        self.assertIn('Decision needed [scope]', self.coord('takeover',**new))
        self.coord('takeover',**new)
        self.coord('decide','scope','Keep original fixture',**new)
        self.assertNotIn('Decision needed',self.coord('status',**new))
        self.assertEqual(len([u for u in read(self.path)['updates'] if u.startswith('Leadership ')]),2)
        self.coord('dispatch','audit','--existing',fail=True)
        self.coord('result','audit',second,'done','see result.txt',**self.green)
        self.tick()
        self.tick()
        self.assertEqual(self.wakes(),2)
        self.assertIn('send-text --pane-id 15 -- Continue', f.log())
        self.assertEqual(f.log().count('spawn '),1)
        self.assertEqual(f.log().count('assignment audit.'),2)
        put(f.home/'result.txt','expected')
        self.coord('verify','audit','--','grep','-qx','expected','result.txt',**new)
        self.assertIn('1/1 verified',self.report(new))

    def report(self, leader):
        self.coord('report',**leader)
        return (self.f.cc/'fleet/notes.tsv').read_text()

    def test_watch_foreground_restart_and_collection(self):
        f = self.f
        self.coord('plan','audit','green','inspect output')
        self.coord('dispatch','audit','--adopt')
        self.assertIn('continuation sent once',self.tick())
        f.hook('UserPromptSubmit',prompt='checking')
        f.hook('Stop',last_assistant_message='waiting')
        self.assertIn('no new action',self.tick())
        f.hook('SessionEnd')
        self.tick(fail=True)
        f.hook('SessionStart')
        self.tick()
        self.tick()
        self.assertEqual(self.wakes(),2)
        f.hook('UserPromptSubmit',prompt='resuming')
        f.hook('Stop',last_assistant_message='waiting')
        report = f.home/'watch.log'
        with report.open('w') as stream:
            watcher = subprocess.Popen(
                ['cc-codex', 'coord', 'watch', '--wake', '--interval', '2'],
                cwd=f.home, env={**f.env, 'WEZTERM_PANE': '13'},
                stdout=stream, stderr=subprocess.STDOUT)
        try:
            path = next((f.cc/'sessions').glob('*.json'))
            with (f.cc/'projects/test'/(f.claude+'.jsonl')).open('a') as out:
                out.write(json.dumps(dict(type='assistant',timestamp=datetime.now(timezone.utc).isoformat(),message=dict(content=[
                    dict(type='text',text='Inspect the test report') ])))+'\n')
            put(path, {**read(path),'statusUpdatedAt':self.task()['since'] + 1})
            for _ in range(100):
                # The watcher saves the ledger before flushing its report.
                if (self.wakes() == 3 and read(self.path)['wake']['state'] == 'sent'
                        and 'idle with fresh activity' in report.read_text()):
                    break
                time.sleep(.1)
        finally:
            watcher.terminate()
            watcher.wait(timeout=5)
        output = report.read_text()
        self.assertEqual(self.wakes(),3,output)
        self.assertIn('idle with fresh activity', output)
        self.assertIn('Inspect the test report',self.coord('collect','audit','done'))
        self.coord('collect','audit','done',fail=True)
        self.coord('verify','audit','--','test','-f','missing',fail=True)
        self.assertEqual(self.task()['state'],'failed')

    def test_old_reply_and_native_interrupt(self):
        f = self.f
        self.coord('plan','audit','green','review stale output')
        self.coord('dispatch','audit','--adopt')
        with (f.cc/'projects/test'/(f.claude+'.jsonl')).open('a') as out:
            out.write(json.dumps(dict(type='assistant',timestamp='2020-01-01T00:00:00Z',
                           message=dict(content=[dict(type='text',text='Old success')])))+'\n')
        path = next((f.cc/'sessions').glob('*.json'))
        put(path, {**read(path),'statusUpdatedAt':self.task()['since'] + 1})
        self.coord('collect','audit','done',fail=True)
        self.assertEqual(self.task()['state'],'assigned')
        self.coord('plan','interrupt','teal','review stopped work')
        leader = dict(sid=f.sid, pane=11)
        with f.codex_session(13, 'teal'):
            f.hook('Stop',last_assistant_message='old result')
            self.coord('dispatch','interrupt','--adopt',**leader)
            f.hook('SessionStart')
            self.coord('collect','interrupt','done',fail=True,**leader)
            f.hook('Interrupt')
        self.coord('collect','interrupt','done',fail=True)
        self.assertIn('Codex stopped with interrupted',self.coord('collect','interrupt','failed'))

    def test_stale_held_cold_and_ambiguous_delivery(self):
        f = self.f
        self.coord('plan','audit','green','check stale response')
        self.coord('dispatch','audit','--adopt')
        time.sleep(1.05)
        self.assertIn('no report',self.coord('status','--stale','1'))
        self.coord('resolve','audit','--owner','helper','--stopped','stale',fail=True)
        put(f.cc/'fleet/hold'/f.sid,'held')
        self.tick(fail=True)
        (f.cc/'fleet/hold'/f.sid).unlink()
        ctx=f.cc/'cache/context'/f.sid
        put(ctx,'10\t1000\t99\t100')
        self.tick(fail=True)
        ctx.unlink()
        self.assertEqual(self.wakes(),0)
        put(f.home/'fail','')
        self.tick(fail=True)
        (f.home/'fail').unlink()
        self.tick(fail=True)
        self.assertEqual(self.wakes(),1)
        self.assertEqual(read(self.path)['wake']['state'],'uncertain')
        self.coord('acknowledge','reviewed failed delivery and resumed manually')
        self.tick()
        self.assertEqual(self.wakes(),1)

    def test_waiting_check_and_no_worker_commands(self):
        f = self.f
        self.coord('plan','audit','green','test output')
        self.coord('dispatch','audit','--adopt')
        cmd = f.command('cc-codex','coord','verify','--wait','10','audit','--','grep','-qx','yes','result')
        check = subprocess.Popen(cmd,env={**f.env,'CODEX_THREAD_ID':f.sid},cwd=f.home,
                                 text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        try:
            time.sleep(.5)
            self.assertEqual(self.task()['state'],'assigned')
            put(f.home/'result','yes')
            self.coord('result','audit',self.task()['attempt'],'done','touch UNTRUSTED',**self.green)
            output = check.communicate(timeout=12)[0]
            self.assertEqual(check.returncode,0,output)
        finally:
            if check.poll() is None:
                check.kill()
                check.wait()
        self.assertEqual(self.task()['state'],'verified')
        self.coord('verify','audit','--','touch','UNTRUSTED',fail=True)
        self.assertFalse((f.home/'UNTRUSTED').exists())

    def test_interrupted_check_cannot_overlap(self):
        f = self.f
        self.coord('plan','audit','green','inspect output')
        self.coord('dispatch','audit','--adopt')
        self.coord('result','audit',self.task()['attempt'],'done','ready',**self.green)
        script = ('from pathlib import Path\nimport time\nPath("running").touch()\n'
                  'for _ in range(100):\n if Path("release").exists(): break\n time.sleep(.1)')
        cmd = f.command('cc-codex','coord','verify','audit','--','python3','-c',script)
        proc = subprocess.Popen(cmd,env={**f.env,'CODEX_THREAD_ID':f.sid},cwd=f.home,
                                stdout=subprocess.DEVNULL)
        try:
            for _ in range(60):
                if (f.home/'running').exists():
                    break
                time.sleep(.05)
            self.assertTrue((f.home/'running').exists())
            proc.terminate()
            proc.wait(timeout=5)
            self.coord('recover-check','audit','still running',fail=True)
            self.coord('verify','audit','--','true',fail=True)
            self.assertEqual(self.task()['state'],'checking')
        finally:
            put(f.home/'release','')
            proc.wait(timeout=5)
        self.coord('recover-check','audit','confirmed stopped')
        self.coord('verify','audit','--','test','-f','release')
        self.assertEqual(self.task()['state'],'verified')

    def test_prompt_guard_and_approval_flags(self):
        f = self.f
        put(f.home/'composer','› unfinished draft')
        f.cmd('wz','send','--idle','--enter',f.sid,'check',fail=True)
        self.assertFalse(f.log())
        # WezTerm also emits a G0 character set selector before style changes.
        put(f.home/'composer','\x1b(B\x1b[0;1m›\x1b(B\x1b[0m '
            '\x1b(B\x1b[0;2m\x1b[38:2::205:214:244mAsk Codex to do anything\x1b(B\x1b[0m')
        f.cmd('wz','send','--idle','--enter',f.sid,'check')
        self.assertEqual(f.log().count('send-text'),2)
        put(f.home/'.config/wezterm/codex-full-access','')
        out=f.cmd('cc-spawn','--codex','--managed','--dry-run')
        self.assertNotIn('--sandbox', out)
        self.assertNotIn('--ask-for-approval',out)
        self.assertIn('--yolo', out)
        asked = f.cmd('cc-spawn','--codex','--managed','--ask','--dry-run')
        self.assertIn('--ask-for-approval on-request', asked)
        self.assertIn('--sandbox workspace-write', asked)
        self.assertNotIn('--yolo', asked)

        fake = f.bin/'codex'
        put(fake, '#!/bin/bash\nprintf "%s " "$@"\n')
        fake.chmod(0o755)
        self.assertIn('--dangerously-bypass-approvals-and-sandbox',
                      f.cmd('cc-codex','run','--','fixture'))
        self.assertEqual(f.cmd('cc-codex','run','--sandbox','workspace-write','--','fixture').split(),
                         ['--no-daemon','--sandbox','workspace-write','--','fixture'])

    def test_mixed_workers_and_claude_succession(self):
        f = self.f
        self.coord('plan','audit','green','check sample independently')
        self.coord('plan','build','builder','produce sample')
        self.coord('dispatch','audit','--existing')
        self.coord('dispatch','build','--new','codex')
        builder = dict(sid=f.extra_codex(14,'builder'),pane=14)
        tasks = read(self.path)['tasks']
        audit, build = tasks['audit']['attempt'], tasks['build']['attempt']
        self.coord('result','build',build,'progress','started',**builder)
        self.coord('result','audit',audit,'done','wrong reporter',**builder,fail=True)
        self.coord('result','build',build,'done','wrong reporter',**self.green,fail=True)
        put(f.home/'sample','valid')
        self.coord('result','build',build,'done','sample ready',**builder)
        self.coord('result','audit',audit,'done','review complete',**self.green)
        self.tick()
        self.tick()
        self.assertEqual(self.wakes(),1)
        f.hook('UserPromptSubmit',prompt='review both results')
        self.coord('verify','build','--','grep','-qx','valid','sample')
        f.hook('Stop',last_assistant_message='audit outstanding')
        panes = read(f.home/'panes')
        put(f.home/'panes', panes + [{**panes[0],'pane_id':15}])
        lead = dict(sid=f.add_claude(15,'replacement'),pane=15,claude=True)
        f.cmd('cc-handover','blue','--to','replacement')
        self.tick(fail=True)
        f.cmd('cc-codex','accept',read(f.trans)['token'],
              CLAUDE_CODE_SESSION_ID=lead['sid'],WEZTERM_PANE='15')
        self.coord('takeover',**lead)
        before = f.log()
        self.tick(fail=True)
        self.coord('verify','audit','--','true',fail=True)
        self.coord('verify','audit','--','test','-s','sample',**lead)
        self.assertIn('2/2 verified',self.report(lead))
        self.assertEqual(self.task()['attempt'],audit)
        self.assertEqual(f.log(),before)

    def test_leader_steps_without_workers(self):
        f = self.f
        self.coord('step','proof','ready','verify evidence')
        self.coord('step','proof','ready','verify evidence',fail=True)
        self.coord('plan','proof','green','duplicate',fail=True)
        self.coord('step','proof','done','wrong actor',fail=True,**self.green)
        self.assertIn('Leader step proof [ready]',f.hook('PostCompact'))
        self.tick(fail=True)
        f.hook('Stop',last_assistant_message='progress')
        self.tick()
        self.tick()
        self.assertEqual(self.wakes(),1)
        f.hook('UserPromptSubmit',prompt='verify evidence')
        self.coord('step','proof','blocked','need decision')
        f.hook('Stop',last_assistant_message='blocked')
        self.tick()
        self.assertEqual(self.wakes(),1)
        self.coord('step','proof','ready','verify corrected data')
        self.tick()
        self.assertEqual(self.wakes(),2)
        self.coord('step','proof','done','evidence saved')
        self.assertFalse(read(self.path)['tasks'])
        self.assertNotIn('Leader step proof [ready]',self.coord('status'))

    def test_native_continuation_once(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='complete a large goal')
        self.coord('step','own','ready','UNTRUSTED detail','--on-stop')
        f.tokens(13000)
        f.hook('PostToolUse')
        reply = json.loads(f.hook('Stop',last_assistant_message='first milestone'))
        self.assertEqual(reply['decision'],'block')
        self.assertNotIn('UNTRUSTED',reply['reason'])
        self.assertIn('coord status',reply['reason'])
        self.assertIn('\tbusy\t', f.cmd('cc-roster','--row','blue'))
        self.assertEqual(f.hook('Stop',last_assistant_message='repeated callback'),'')
        self.tick()
        self.assertFalse(f.log())

    def test_native_continuation_guards(self):
        f = self.f
        for case in ('active','context','question','hold','blocked','new prompt','decision','done'):
            with self.subTest(case=case):
                f.hook('UserPromptSubmit',prompt='continue')
                self.coord('step','own','ready','test '+case,'--on-stop')
                f.tokens(70000 if case == 'context' else 12000)
                f.hook('PostToolUse')
                hold = f.cc/'fleet/hold'/f.sid
                if case == 'hold':
                    put(hold,'pause')
                if case in ('blocked','done'):
                    self.coord('step','own',case,'evidence')
                if case == 'decision':
                    self.coord('decision','scope','requires Jacob')
                if case == 'new prompt':
                    f.hook('UserPromptSubmit',prompt='change direction')
                reply = f.hook('Stop',last_assistant_message='choice?' if case == 'question' else 'progress',
                               stop_hook_active=case=='active')
                self.assertFalse(reply)
                hold.unlink(missing_ok=True)
                if case == 'decision':
                    self.coord('decide','scope','existing scope')
        self.assertFalse(f.log())

    def test_competing_watchers(self):
        f = self.f
        self.coord('plan','audit','green','verify a fixture')
        cmd = ['cc-codex','coord','watch','--wake','--once']
        procs = [subprocess.Popen(cmd,cwd=f.home,env={**f.env,'WEZTERM_PANE':'13'},
                  stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for _ in range(2)]
        for proc in procs:
            output = proc.communicate(timeout=10)[0]
            self.assertEqual(proc.returncode,0,output)
        self.assertEqual(self.wakes(),1)
        self.assertEqual(f.log().count('send-text'),2)
        self.assertEqual(self.task()['state'],'planned')

    def test_real_sandbox_refuses_takeover(self):
        if Path('/proc/1/comm').read_text().strip() != 'codex':
            self.skipTest('requires Codex command sandbox')
        f = self.f
        f.cmd('cc-roster','--digest')
        check = subprocess.run(['cc-codex','coord','takeover'],cwd=f.home,
              env={**f.env,'CODEX_THREAD_ID':f.sid},text=True,capture_output=True)
        self.assertNotEqual(check.returncode,0)
        self.assertIn('host visibility',check.stderr)
        snapshot = f.cc/'cache/fleet-live'
        snapshot.unlink()
        original = self.path.read_bytes()
        for args in [('status',),('step','invalid','ready','no snapshot')]:
            check = subprocess.run(['cc-codex','coord',*args],cwd=f.home,
                  env={**f.env,'CODEX_THREAD_ID':f.sid},text=True,capture_output=True)
            self.assertNotEqual(check.returncode,0)
            self.assertIn('Activity and vacancy unknown',check.stderr)
            self.assertNotIn('Recorded leader absent',check.stdout)
        self.assertEqual(original,self.path.read_bytes())


if __name__ == '__main__':
    unittest.main(verbosity=2)
