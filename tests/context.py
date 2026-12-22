"""Focused fleet telemetry and ownership regressions, using disposable PTYs."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time
import unittest

import fleet


class Context(unittest.TestCase):
    def setUp(self):
        self.f = f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.ctx = f.cc/'cache/context'/f.sid
        self.live = f.root/'live/11.json'

    def test_scheduled_source(self):
        f = self.f
        old = int(time.time())-20
        path = next((f.cc/'sessions').glob('*.json'))
        fleet.put(path, dict(json.loads(path.read_text()), statusUpdatedAt=old*1000+25))
        fleet.put(f.cc/'wezterm-state/12', f'working\t{old}\t\t{f.claude}\n')
        def scheduled():
            return subprocess.run([fleet.REPO/'hooks/cc-hold.sh','prompt'], env=f.env,
                input=json.dumps(dict(session_id=f.claude,prompt='scheduled')),text=True,
                capture_output=True).returncode
        self.assertEqual(scheduled(), 0)
        f.cmd('cc-handover','green','--to','blue')
        self.assertEqual(scheduled(), 2)
        e = json.loads((f.root/'transfers'/f.claude).read_text())
        f.cmd('cc-codex','accept',e['token'],CODEX_THREAD_ID=f.sid)
        self.assertEqual(scheduled(), 2)
        self.assertEqual(f.log().count('send-text'),2)

    def test_claude_receiver_uses_spawn_default(self):
        f = self.f
        f.hook('Stop', last_assistant_message='ready to transfer')
        f.cmd('cc-handover', 'blue', '--new', '--tab', '--claude')
        self.assertIn('--dangerously-skip-permissions', f.log())
        self.assertNotIn('--ask', f.log())
        self.assertNotIn('--permission-mode default', f.log())

    def test_transfer_launch(self):
        f = self.f
        fleet.put(f.home/'.config/wezterm/codex-full-access','')
        args = ('cc-handover','green','--new','--tab','--codex')
        self.assertIn('--yolo', f.cmd(*args, '--dry-run'))
        f.cmd(*args)
        self.assertNotIn('--sandbox', f.log())
        self.assertNotIn('--ask-for-approval', f.log())
        self.assertNotIn('approval_policy', f.log())
        self.assertNotIn('approvals_reviewer', f.log())
        self.assertNotIn('kill-pane',f.log())

    def event(self, rowtype, **kw):
        with self.f.rollout.open('a') as stream:
            print(json.dumps(dict(type=rowtype, timestamp=datetime.now(timezone.utc).isoformat(),
                                  payload=kw)),file=stream)

    def test_hook_and_compaction(self):
        f = self.f
        self.event('event_msg',type='task_started',turn_id='t',model_context_window=258400)
        self.event('turn_context',model='gpt-6.3-astra',turn_id='t')
        f.hook('UserPromptSubmit',prompt='test')
        def request(n, model='gpt-6.3-astra', status='completed'):
            f.hook('PostModelRequest',turn_id='t',model=model,status=status,
                   token_usage=dict(total_tokens=n))
            return json.loads(self.live.read_text())['usage']
        self.assertEqual(request(145234),[56,258400,145234])
        self.assertIn('56%', f.hook('PostToolUse'))
        self.assertIsNone(request(222222,status='failed'))
        self.assertIsNone(request(222222,model='unknown'))
        f.hook('PreCompact')
        f.hook('PostCompact')
        self.assertIsNone(request(210000))
        self.assertFalse(self.ctx.exists())
        self.event('event_msg',type='token_count',info=dict(total_token_usage=dict(total_tokens=900000),
            last_token_usage=dict(total_tokens=17000),model_context_window=200000))
        f.hook('PostToolUse')
        self.assertEqual(json.loads(self.live.read_text())['usage'],[8,200000,17000])
        f.hook('Stop',last_assistant_message='done\nFLEET_HANDOVER_READY')
        self.assertFalse(f.trans.exists())

    def test_expiry(self):
        f = self.f
        f.tokens(45678)
        f.hook('PostToolUse')
        fields = self.ctx.read_text().strip().split('\t')
        fields[13] = str(int(time.time())-1)
        fleet.put(self.ctx,'\t'.join(fields)+'\n')
        def blue():
            return next(x for x in json.loads(f.cmd('cc-fleet','--fresh','--json')) if x['name']=='blue')
        self.assertIsNone(blue()['context_percent'])
        self.assertNotIn('\t45\t', f.cmd('cc-board','--tsv','--all'))
        f.hook('Stop',last_assistant_message='done')
        self.assertEqual(blue()['context_tokens'],45678)
        self.assertIn('last 45%',f.cmd('cc-codex','status'))
        self.assertNotIn('Codex ·',f.cmd('cc-peers'))
        f.hook('SessionEnd')
        self.assertFalse(self.ctx.exists())

    def test_approval_claim(self):
        f = self.f
        f.hook('PermissionRequest',tool_name='Bash')
        f.coord('takeover','--vacant','--goal','check')
        f.cmd('cc-codex','guard','11',f.sid,'successor',fail=True)
        f.hook('PermissionRequest',tool_name='Other')
        f.coord('takeover',fail=True)


    def test_claude(self):
        f = self.f
        sid = f.claude
        ctx = f.cc/'cache/context'/sid
        current = dict(input_tokens=1111, cache_creation_input_tokens=12000,
                       cache_read_input_tokens=130000,output_tokens=4000)
        window = dict(current_usage=current,context_window_size=1000000,used_percentage=16,
                      total_input_tokens=55555555)
        def render():
            result = subprocess.run(['bash',fleet.REPO/'statusline.sh'], cwd=f.home, env=f.env,
                input=json.dumps(dict(session_id=sid,context_window=window,cwd=str(f.home),
                model=dict(id='claude-opus-test',display_name='Opus'))),capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
        def warning():
            return subprocess.check_output([fleet.REPO/'hooks/cc-context-nag.sh'], env=f.env,
                cwd=f.home,input=json.dumps(dict(session_id=sid)),text=True)
        render()
        fields = ctx.read_text().strip().split('\t')
        self.assertEqual(fields[11:13],['143111','claude-opus-test'])
        self.assertFalse(warning())
        fleet.put(f.home/'docs/notes/.fleet-coordinator.json',dict(leader=sid))
        self.assertIn('143k',warning())
        self.assertFalse(warning())
        window['current_usage'] = None
        render()
        self.assertFalse(ctx.exists())
        window.update(current_usage=current, used_percentage=80)
        render()
        fields = ctx.read_text().strip().split('\t')
        fields[16] = str(int(time.time())-320)
        fleet.put(ctx,'\t'.join(fields)+'\n')
        self.assertFalse(warning())

    def test_profiles(self):
        f = self.f
        options = f.cc/'fleet/context-budgets.tsv'
        fleet.put(options,'codex\tgpt-6.3-astra\tworker\t20\t30\t40\n')
        f.hook('UserPromptSubmit',prompt='check')
        self.event('event_msg',type='task_started',turn_id='a',model_context_window=100000)
        self.event('turn_context',model='gpt-6.3-astra',turn_id='a')
        f.tokens(21000)
        self.assertIn('21%',f.hook('PostToolUse'))
        f.tokens(31000)
        self.assertIn('FLEET_HANDOVER_READY',f.hook('PostToolUse'))
        f.tokens(41000)
        self.assertIn('41%',f.hook('PostToolUse'))
        self.assertFalse(f.hook('PostToolUse'))
        fleet.put(options,'codex\tgpt-6.3-astra\tworker\t20\t99\t12\n')
        f.hook('PostToolUse')
        self.assertEqual(json.loads(self.live.read_text())['budget'],[55000,70000,85000])
        self.assertFalse(json.loads(f.record.read_text())['armed'])

    def test_bad_ledger_never_confers_leadership(self):
        f = self.f
        path = f.home/'docs/notes/.fleet-coordinator.json'
        f.hook('UserPromptSubmit',prompt='check')
        f.tokens(80000)
        fleet.put(path,dict(leader=f.sid))
        self.assertIn('FLEET_HANDOVER_READY',f.hook('PostToolUse'))
        for value in ['{',dict(leader=None),dict(leader=f.sid,root='/different')]:
            fleet.put(path,value)
            self.assertIn('role unknown, check coordinator ledger',f.cmd('cc-codex','status'))
            self.assertNotIn('FLEET_HANDOVER_READY',f.hook('PostToolUse'))
            record = json.loads(f.record.read_text())
            self.assertFalse(record['armed'])
            self.assertEqual(record['role'],'unknown')
            self.assertEqual(record['budget'],[40000,55000,70000])
        self.assertFalse(f.log())

    def test_replay(self):
        f = self.f
        f.hook('UserPromptSubmit',prompt='test')
        f.tokens(90000)
        f.hook('PostToolUse')
        previous=f.rollout.read_text().splitlines()[-1]
        f.hook('PreCompact')
        f.hook('PostCompact')
        with f.rollout.open('a') as out:
            print(previous,file=out)
        f.hook('PostToolUse')
        self.assertFalse(self.ctx.exists())
        self.event('event_msg',type='token_count',info=dict(total_token_usage=dict(total_tokens=500000),
                                                          model_context_window=100000))
        f.hook('PostToolUse')
        self.assertFalse(self.ctx.exists())
        f.hook('Stop',last_assistant_message='test\nFLEET_HANDOVER_READY')
        self.assertFalse(f.trans.exists())


    def test_manual_and_auto_review(self):
        f = self.f
        self.event('event_msg',type='task_started',turn_id='a',model_context_window=258400)
        self.event('turn_context',model='gpt-6.3-astra',turn_id='a',effort='high',
                   approvals_reviewer='auto_review')
        f.hook('UserPromptSubmit',prompt='verify')
        f.hook('PostModelRequest',turn_id='a',model='gpt-6.3-astra',status='completed',
               token_usage=dict(total_tokens=81504))
        f.hook('PermissionRequest',tool_name='Bash')
        row=json.loads(self.live.read_text())
        self.assertEqual((row['status'],row['effort'],row['reviewer']),('waiting','high','auto_review'))
        self.assertIn('effort high, reviewer auto_review',f.cmd('cc-codex','status'))
        self.assertIn('reviewing',f.cmd('cc-codex','status'))
        f.cmd('cc-codex','guard','11',f.sid,'message',fail=True)
        self.assertFalse((f.home/'notifications').exists())
        self.event('turn_context',model='gpt-6.3-astra',turn_id='a',effort='medium',
                   approvals_reviewer='user')
        f.hook('PermissionRequest',tool_name='Bash')
        for _ in range(50):
            if (f.home/'notifications').exists():
                break
            time.sleep(.01)
        self.assertEqual((f.home/'notifications').read_text().count('Approval requested'),1)
        self.assertIn('effort medium, reviewer user',f.cmd('cc-codex','status'))

    def test_warning_across_prompts(self):
        f=self.f
        f.tokens(91000)
        self.assertIn('Urgent',f.hook('PostToolUse'))
        f.hook('UserPromptSubmit',prompt='again')
        f.tokens(92000)
        self.assertFalse(f.hook('PostToolUse'))
        self.assertFalse(json.loads(f.record.read_text())['armed'])
        f.hook('PostCompact')
        f.tokens(93000)
        self.assertIn('Urgent',f.hook('PostToolUse'))


if __name__ == '__main__':
    unittest.main()
