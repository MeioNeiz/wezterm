"""Run with python3 tests/fleet.py. Isolated HOME, fake mux and disposable PTYs."""
import contextlib
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pty
import subprocess
import tempfile
import time
import unittest
import uuid

REPO = Path(__file__).resolve().parents[1]


def put(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value if isinstance(value,str) else json.dumps(value))


class Fleet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = h = Path(tmp.name)
        self.cc = h/'.claude'
        self.bin = b = self.cc/'bin'
        self.root = h/'.codex/fleet'
        b.mkdir(parents=True)
        for src in (REPO/'bin').iterdir():
            if src.name not in ('wzcli','wz'):
                (b/src.name).symlink_to(src)
        self.env = dict(HOME=str(h), PATH=f'{b}:/usr/bin:/bin', SHELL='/bin/bash', TERM='xterm-256color',
                        LANG='C.UTF-8', WEZTERM_PANE='11', CC_CODEX_NAME='blue')
        panes=[dict(pane_id=p, workspace='test', tab_id=1, window_id=1,
                    title='agent',cursor_x=2,cursor_y=0,cwd=h.as_uri(),size=dict(rows=40,cols=160)) for p in (11,12,13,14)]
        put(h/'panes',panes)
        put(b/'wzcli','''#!/bin/bash
case "$1" in
list) cat "$HOME/panes" ;;
get-text) if [[ -f $HOME/composer ]]; then cat "$HOME/composer"
          elif [[ -f $HOME/.codex/fleet/live/$3.json ]]; then echo '› '
          else echo '❯ '; fi ;;
*) echo "$@" >>"$HOME/actions"
   [[ ! -f $HOME/fail ]] || exit 2
   # Simulate provider receipts for submitted transfer prompts only.
   draft="$HOME/brief-$3"
   if [[ $1 == send-text && $4 == -- && $5 == *"Read the explicit handover brief"* ]]; then
       printf '%s' "$5" >"$draft"
   elif [[ $4 == --no-paste && -f $draft && ! -f $HOME/lost ]]; then
       sid=$(cat "$HOME/.claude/wezterm-sessions/$3")
       rec="$HOME/.codex/fleet/records/$sid.json"
       if [[ -f $rec ]]; then
           jq --rawfile text "$draft" '.promptAt += 1 | .request=$text' "$rec" >"$rec.tmp"
           mv "$rec.tmp" "$rec"
       else
           jq -nc --arg sid "$sid" --rawfile text "$draft" \
             '{sessionId:$sid,type:"user",message:{content:$text}}' \
             >>"$HOME/.claude/projects/test/$sid.jsonl"
       fi
       rm "$draft"
   fi
   [[ $1 != spawn && $1 != split-pane ]] || echo 14 ;;
esac
''')
        put(b/'wz','#!/bin/bash\necho "$@" >>"$HOME/notifications"\n')
        for path in (b/'wzcli',b/'wz'):
            path.chmod(0o755)
        self.sid = str(uuid.uuid4())
        self.record = self.root/'records'/(self.sid+'.json')
        self.trans = self.root/'transfers'/self.sid
        self.rollout = h/'.codex/sessions/2026/12/19'/('rollout-test-'+self.sid+'.jsonl')
        put(self.rollout, json.dumps(dict(type='session_meta',payload=dict(id=self.sid)))+'\n')
        self.pid, self.pipe = self.terminal('codex')
        self.claude = self.add_claude(12,'green')
        self.hook('SessionStart')
        self.assertTrue(self.record.exists())
        put(self.cc/'cache/reap-stamp','1')

    def terminal(self, name, native_args=None):
        rd,wr=os.pipe()
        pid,fd=pty.fork()
        if not pid:
            os.close(wr)
            if name == 'claude':
                # cc-account reads /proc/PID/environ. Only exec replaces the
                # caller's initial environment with the fixture's account.
                os.dup2(rd, 0)
                code = """import ctypes, os
ctypes.CDLL(None).prctl(15, b'claude', 0, 0, 0)
os.write(1, b'+')
os.read(0, 1)
"""
                os.execve('/usr/bin/python3', ['claude', '-c', code], self.env)
            if native_args:
                os.chdir(self.home)
                os.dup2(rd,0)
                code = """import ctypes,os,subprocess,sys
from pathlib import Path
ctypes.CDLL(None).prctl(15,b'codex',0,0,0)
for line in sys.stdin:
    result=subprocess.run(['cc-codex','hook'],input=line,capture_output=True,text=True)
    Path('reply').write_text(result.stdout)
"""
                os.execve('/usr/bin/python3',['codex','-c',code,*native_args],self.env)
            ctypes.CDLL(None).prctl(15, name.encode(), 0,0,0)
            for line in os.fdopen(rd):
                # Exercise commands which verify the foreground Codex parent.
                request=json.loads(line)
                if request.get('work_args'):
                    result=subprocess.run([self.bin/'cc-codex','work',*request['work_args']],
                        env={**self.env,'CODEX_THREAD_ID':request['session_id']},
                        cwd=self.home,capture_output=True,text=True)
                    self.publish_reply([result.returncode, result.stdout, result.stderr])
                    continue
                result=subprocess.run([self.bin/'cc-codex','hook'],input=line,env=self.env,
                                      cwd=self.home,capture_output=True,text=True)
                self.publish_reply(result.stdout)
            os._exit(0)
        os.close(rd)
        def cleanup():
            os.close(wr)
            os.waitpid(pid,0)
            os.close(fd)
        self.addCleanup(cleanup)
        if name == 'claude':
            self.assertEqual(os.read(fd, 1), b'+')  # prctl before registration
        return pid,wr

    def add_claude(self, pane, name):
        pid,_=self.terminal('claude')
        sid=str(uuid.uuid4())
        put(self.cc/'sessions'/f'{pid}.json',dict(pid=pid,sessionId=sid,name=name,status='idle',
            statusUpdatedAt=int(time.time()*1000),startedAt=1234,cwd=str(self.home)))
        put(self.cc/'wezterm-sessions'/str(pane),sid+'\n')
        put(self.cc/'projects/test'/(sid+'.jsonl'),'{"type":"user","message":{"content":"test task"}}\n')
        return sid

    def publish_reply(self, value):
        # The parent polls for existence. Even an empty reply can be valid.
        with tempfile.NamedTemporaryFile(dir=self.home, mode='w', delete=False) as f:
            f.write(value if isinstance(value, str) else json.dumps(value))
        os.replace(f.name, self.home/'reply')

    def hook(self,event,**kw):
        reply=self.home/'reply'
        reply.unlink(missing_ok=True)
        os.write(self.pipe,(json.dumps(dict(hook_event_name=event,session_id=self.sid,
                 cwd=str(kw.pop('cwd', self.home)),
                 transcript_path=str(self.rollout),**kw))+'\n').encode())
        for _ in range(300):
            if reply.exists():
                break
            time.sleep(.01)
        self.assertFalse((self.root/'errors/hook').exists())
        return reply.read_text()

    def command(self, *args):
        # Disposable PTYs are visible inside the test namespace. Model a host
        # for these fixture operations only. Keep the actual roster, process,
        # pane, workspace and receipt checks, and never touch the real HOME.
        if (args[:2] in (('cc-codex','coord'), ('cc-codex','accept'))
                and Path('/proc/1/comm').read_text().strip() == 'codex'):
            return ['python3','-B','-c', f"""
import sys, os, pathlib, unittest.mock
assert pathlib.Path.cwd() == pathlib.Path.home() == pathlib.Path({str(self.home)!r})
assert (pathlib.Path.home()/'.claude/bin/wzcli').read_text().startswith('#!/bin/bash\\ncase')
sys.path.insert(0, {str(REPO/'fleet')!r})
import codex_fleet
os.umask(0o077)
with unittest.mock.patch.object(codex_fleet, 'sandbox', return_value=False):
    codex_fleet.main(sys.argv[1:])
""", *args[1:]]
        return args

    def cmd(self,*args,fail=False,**env):
        if args[:2] == ('cc-codex','accept') and env.get('CODEX_THREAD_ID'):
            self.cmd('cc-roster','--digest')
        result=subprocess.run(self.command(*args),env={**self.env,**env},cwd=self.home,text=True,
                              capture_output=True,timeout=15)
        self.assertEqual(result.returncode!=0,fail,(args,result.stdout,result.stderr))
        self.last_err=result.stderr
        if args == ('cc-roster','--digest') and not fail:
            # The fixture filesystem clock can lead the process clock by a
            # second. Model a completed digest from the preceding tick.
            stamp = int(time.time()) - 2
            os.utime(self.cc/'cache/fleet-live', (stamp, stamp))
        return result.stdout

    def log(self):
        p=self.home/'actions'
        return p.read_text() if p.exists() else ''

    def tokens(self, value):
        with self.rollout.open('a') as f:
            for msg in [dict(type='item_completed',item=dict(type='UserMessage',content=[dict(text='implement test')])),
                        dict(type='token_count',info=dict(last_token_usage=dict(total_tokens=value),
                             total_token_usage=dict(total_tokens=9999999),model_context_window=100000))]:
                print(json.dumps(dict(timestamp=datetime.now(timezone.utc).isoformat(),type='event_msg',payload=msg)),file=f)

    def test_mixed(self):
        self.assertEqual(self.cmd('cc-roster','--provider','blue').strip(),'codex')
        self.assertEqual(self.cmd('cc-roster','--provider','green').strip(),'claude')
        self.assertIn('\tblue\n',self.cmd('cc-peers','--tsv'))
        self.hook('UserPromptSubmit',prompt='review')
        self.tokens(56000)
        self.assertIn('56%',self.hook('PostToolUse'))
        self.assertEqual(self.hook('PostToolUse'),'')
        self.cmd('cc-roster','--digest')
        self.assertIn('codex\tblue', (self.cc/'cache/fleet-digest').read_text())
        self.assertIn('blue\tbusy',self.cmd('cc-fleet','--fresh','--tsv'))
        rows=json.loads(self.cmd('cc-fleet','--json','--fresh'))
        self.assertEqual(sorted(x['provider'] for x in rows),['claude','codex'])
        blue=next(x for x in rows if x['provider']=='codex')
        self.assertEqual(blue['context_percent'],56)
        self.assertIsNone(blue['resume_tokens'])
        board=self.cmd('cc-board','--tsv','--all')
        self.assertIn('blue\tbusy',board)
        self.assertIn('\t56\t',board)
        self.hook('PermissionRequest',tool_name='Bash')
        self.assertIn('waiting',self.cmd('cc-roster','--row','blue'))
        self.hook('Interrupt')
        self.assertIn('errored',self.cmd('cc-roster','--row','blue'))
        self.hook('Stop',last_assistant_message='done?')
        self.assertIn('done?',self.cmd(REPO/'bin/wz','last','blue'))
        self.hook('SessionEnd')
        self.cmd('cc-roster','--row','blue',fail=True)
        for f in (self.cc/'sessions').iterdir():
            f.unlink()
        self.cmd('cc-roster','--digest')
        self.assertFalse(any(line[0].isdigit() for line in (self.cc/'cache/fleet-digest').read_text().splitlines()))
        self.cmd('cc-fleet','--fresh','--tsv')
        self.assertFalse((self.cc/'cache/fleet-rows').read_text().strip())

    def test_codex_turn_state_without_gui_digest(self):
        # No digest refresh between hooks. The old cache lagged one state behind.
        def check(state, finished=False, previous=False):
            rows = json.loads(self.cmd('cc-fleet', '--json'))
            worker = next(x for x in rows if x['id'] == self.sid)
            last = json.loads(self.cmd(REPO/'bin/wz', 'last', 'blue', '--json'))
            for result in [worker, last]:
                self.assertEqual(result['state'], state)
                self.assertIs(result['turn_finished'], finished)
            self.assertEqual(last['text'], 'done?' if finished or previous else '')
            self.assertEqual(bool(last['reply_time']), finished or previous)
            self.assertIs(last['ends_in_question'], finished or previous)
            if previous:
                self.assertIn('previous turn', self.cmd(REPO/'bin/wz', 'last', 'blue'))
            if state == 'waiting':
                self.assertEqual(worker['blocked_on'], 'Bash')

        check('idle')
        self.hook('UserPromptSubmit', prompt='work')
        check('busy')
        self.hook('PermissionRequest', tool_name='Bash')
        check('waiting')
        self.hook('Interrupt')
        check('errored')
        self.hook('Stop', last_assistant_message='done?')
        check('idle', finished=True)
        self.assertIn('?% done', self.cmd('cc-fleet'))
        self.hook('UserPromptSubmit', prompt='next turn')
        check('busy', previous=True)
        self.hook('SessionEnd')
        self.hook('SessionStart', source='resume')
        check('idle', previous=True)

    def test_compaction(self):
        self.hook('UserPromptSubmit',prompt='initial task')
        self.cmd('cc-codex','note','decision and next step',CODEX_THREAD_ID=self.sid)
        self.tokens(75000)
        self.assertIn('FLEET_HANDOVER_READY',self.hook('PostToolUse'))
        self.hook('PreCompact')
        before=self.root/'checkpoints'/(self.sid+'.before.md')
        self.assertIn('decision and next step',before.read_text())
        self.assertIn('initial task',before.read_text())
        self.assertIn('Recover progress',self.hook('PostCompact'))
        self.assertFalse((self.cc/'cache/context'/self.sid).exists())
        self.hook('Stop',last_assistant_message='done\nFLEET_HANDOVER_READY')
        self.assertFalse(self.trans.exists())
        self.assertFalse(self.log())

    def test_automatic(self):
        self.hook('UserPromptSubmit',prompt='work')
        self.tokens(81000)
        self.hook('PostToolUse')
        self.hook('Stop',last_assistant_message='continue tests\nFLEET_HANDOVER_READY')
        for _ in range(100):
            if self.trans.exists() and json.loads(self.trans.read_text())['state']=='pending':
                break
            time.sleep(.05)
        self.assertTrue(self.trans.exists(),self.log())
        self.assertEqual(self.log().count('spawn '),1)
        self.assertIn('CC_CODEX_NAME=blue-next', self.log())
        self.cmd('cc-handover','blue','--new',fail=True)
        self.assertNotIn('kill-pane',self.log())
        self.assertIn('pending',self.cmd('cc-codex','status'))

    def test_one_in_t3_is_handed_over_there(self):
        """Also one that no window has shown, by whatever calls cc-handover"""
        (self.bin/'cc-t3').unlink()
        put(self.bin/'cc-t3', f"#!/bin/bash\nprintf 'mcp:1\\t{self.claude}\\tgreen\\tidle\\twork"
                              f"\\t{self.home}\\t1\\n'\n")
        (self.bin/'cc-codex').unlink()
        put(self.bin/'cc-codex', f'''#!/bin/bash
[[ $1 != into-t3 ]] || {{ echo "$@" >>"$HOME/into"; exit 0; }}
exec "{REPO}/bin/cc-codex" "$@"
''')
        for name in ('cc-t3', 'cc-codex'):
            (self.bin/name).chmod(0o755)
        self.add_claude(13, 'red')
        into = self.home/'into'
        for args in (['--tab', '--claude'], ['--keep'], ['--tab', '--codex'], ['--window', '--claude']):
            self.cmd('cc-handover', 'green', '--new', *args, '--dry-run')
            self.assertIn(self.claude, into.read_text(), args)
            into.unlink()
            # As if no window had shown it yet
            (self.cc/f'fleet/t3-threads/{self.claude}.json').unlink()
        self.cmd('cc-account', 'switch', 'green', '--to', 'codex', '--dry-run')
        self.assertIn('--provider=codex', into.read_text())
        into.unlink()
        for args in (['green', '--new', '--native'], ['red', '--new'], ['green', '--to', 'red'],
                     ['green', '--fork']):
            self.cmd('cc-handover', *args, '--dry-run')
            self.assertFalse(into.exists(), args)

    def test_a_message_to_a_thread_no_window_has_shown(self):
        real = REPO/'bin/cc-codex'
        for name, does in (
                ('cc-roster', f"printf '{self.claude}\\tgreen\\tbusy\\t\\t-\\t{self.home}\\t1\\t1\\t1\\n'"),
                ('cc-t3', f"printf 'mcp:1\\t{self.claude}\\tgreen\\tbusy\\twork\\t{self.home}\\t1\\n'"),
                ('cc-codex', f'[[ $2 != send ]] || {{ echo "$@" >"$HOME/sent"; exit 0; }}\n'
                             f'exec "{real}" "$@"')):
            (self.bin/name).unlink()
            put(self.bin/name, f'#!/bin/bash\n{does}\n')
            (self.bin/name).chmod(0o755)
        self.cmd(REPO/'bin/wz', 'send', '--later', 'green', 'hello')
        self.assertEqual((self.home/'sent').read_text(),
                         f't3 send {self.claude} {self.claude} green later hello\n')

    def test_dry(self):
        self.add_claude(13,'red')
        for args in [('green','--to','red'),('green','red','--to','blue'),
                     ('green','--new','--keep'),('green','--fork'),('blue','--fork'),
                     ('blue','--new','--claude'),('blue','--save')]:
            self.cmd('cc-handover', *args,'--dry-run')
        self.cmd('cc-account','switch','green','--to','codex','--dry-run')
        for flags in ((), ('--fleet-ui',)):
            preview = self.cmd('cc-spawn','--codex','--dry-run',*flags)
            self.assertNotIn('model_reasoning_effort=',preview)
        for effort in ('medium','high','max'):
            self.assertIn('model_reasoning_effort='+effort,
                          self.cmd('cc-spawn','--codex','--dry-run','--effort',effort))
        self.assertFalse(self.log())
        self.assertFalse(self.trans.exists())

    def test_guard(self):
        self.cmd('cc-handover','blue','--to','14',fail=True)
        self.cmd('cc-spawn','--resume',self.sid,fail=True)
        self.cmd('cc-spawn','--codex','--fork',self.claude,fail=True)
        put(self.cc/'cache/context'/self.claude,'11\t100000\t1\t1\n')
        put(self.cc/'wezterm-state/12',f'errored\t{int(time.time())}\trefused\t{self.claude}\n')
        self.cmd('cc-handover','blue','--to','12',fail=True)
        self.cmd(REPO/'bin/wz','send','green','message',fail=True)
        put(self.cc/'wezterm-sessions/11',str(uuid.uuid4())+'\n')
        self.cmd(REPO/'bin/wz','send','--force','11','message',fail=True)
        self.cmd('cc-roster','--row','blue',fail=True)
        self.assertFalse(self.log())

    def test_failed_paste(self):
        self.hook('Stop',last_assistant_message='test changes')
        self.add_claude(13,'red')
        put(self.home/'fail','')
        self.cmd('cc-handover','green','--to','red',fail=True)
        self.cmd('cc-handover','blue','--to','red',fail=True)
        self.assertNotIn('--no-paste',self.log())
        self.assertIn('uncertain',self.trans.read_text())
        self.cmd('cc-handover','blue','--new',fail=True)
        self.cmd('cc-codex','cancel',json.loads(self.trans.read_text())['token'])
        self.assertFalse(self.trans.exists())

    def test_both_directions(self):
        self.hook('Stop',last_assistant_message='implemented A, next B')
        self.cmd('cc-account','switch','blue','--to','claude','--then','finish C')
        e=json.loads(self.trans.read_text())
        self.assertIn('finish C',Path(e['path']).read_text())
        self.assertNotIn('--resume',self.log())
        self.cmd('cc-codex','accept',e['token'],fail=True)
        put(self.cc/'wezterm-sessions/14',e['receiver']+'\n')
        # Codex keeps no text of a blocked prompt, the hook does
        self.assertIn('"block"',self.hook('UserPromptSubmit',prompt='[from red] the late patch'))
        out=self.cmd('cc-codex','accept',e['token'],CLAUDE_CODE_SESSION_ID=e['receiver'],WEZTERM_PANE='14')
        self.assertIn('From red to blue, blocked as it was frozen',out)
        self.assertIn('\n| [from red] the late patch',out)
        self.assertFalse((self.root/'frozen'/self.sid).exists())
        self.assertIn('accepted',self.trans.read_text())
        self.cmd('cc-account','switch','green','--to','codex')
        self.assertIn('CC_CODEX_NAME=green-next',self.log())
        self.assertNotIn('kill-pane',self.log())

    def test_restore(self):
        self.cmd('cc-restore','--run','100','--save','11=test','12=test')
        self.hook('SessionEnd')
        self.assertIn('codex',self.cmd('cc-restore','--run','100'))
        self.assertIn('resume '+self.sid,self.cmd('cc-restore','resume','--run','100','blue','--dry-run'))
        file=self.cc/'fleet/restore/100.tsv'
        put(file,'\n'.join('\t'.join('1' if i==6 else field for i,field in enumerate(row.split('\t')))
                         for row in file.read_text().splitlines())+'\n')
        out=self.cmd('cc-restore','resume','--run','100','blue','--dry-run')
        self.assertIn('cold',out)
        self.assertNotIn('resume '+self.sid,out)
        self.assertFalse(self.log())


    def test_stale_and_missing_samples(self):
        self.hook('UserPromptSubmit',prompt='initial task')
        self.tokens(78000)
        rows=self.rollout.read_text().splitlines()
        put(self.rollout,rows[0]+'\n'+json.dumps({**json.loads(rows[-1]),'timestamp':'2001-01-01T00:00:00Z'})+'\n')
        self.assertFalse(self.hook('PostToolUse'))
        self.assertFalse((self.cc/'cache/context'/self.sid).exists())
        self.tokens(90000)
        self.assertIn('90%',self.hook('PostToolUse'))
        with self.rollout.open('a') as f:
            print(json.dumps(dict(type='event_msg',payload=dict(type='token_count',info=None))),file=f)
        self.hook('Stop',last_assistant_message='test\nFLEET_HANDOVER_READY')
        self.assertFalse(json.loads(self.record.read_text()).get('usage'))
        self.assertFalse(self.log())

    def test_restart_reservation(self):
        self.cmd('cc-restore','--run','100','--save','11=test','12=test')
        self.hook('SessionEnd')
        args=('cc-restore','resume','--run','100','blue')
        self.cmd(*args)
        self.assertIn('restore pending',self.cmd(*args))
        self.assertEqual(self.log().count('spawn '),1)
        self.assertIn('resume '+self.sid,self.log())

    def test_roster_survives_a_vanished_pane_file(self):
        # A dangling link is listed and cannot be read, as a file removed in between
        put(self.cc/'wezterm-state/12',f'errored\t{int(time.time())+5}\tsay: 12:30\t{self.claude}\n')
        before=self.cmd('cc-roster')
        self.assertRegex(before,rf'{self.claude}\tgreen\terrored\t[^\t]*\t12\t')
        for place in ('wezterm-sessions','wezterm-state'):
            for name in ('0','99'):
                (self.cc/place/name).symlink_to(self.home/'gone')
        self.assertEqual(self.cmd('cc-roster'),before)

    def test_messaging(self):
        # submitting and its receipt: tests/send.py
        self.cmd(REPO/'bin/wz','send','--paste','blue','hello')
        self.assertEqual(self.log().count('send-text'),1)
        put(self.home/'fail','')
        self.cmd(REPO/'bin/wz','send','green','hello',fail=True)
        # Three tries, as the prompt stays empty
        self.assertEqual(self.log().count('send-text'),4)
        self.add_claude(13,'Blue')
        self.cmd('cc-roster','--pane','blue',fail=True)
        self.cmd(REPO/'bin/wz','send','blue','hello',fail=True)
        self.assertEqual(self.log().count('send-text'),4)

    def test_no_handover_into_a_draft(self):
        self.hook('Stop',last_assistant_message='next step')
        self.add_claude(13,'red')
        put(self.home/'composer','❯ half a thought\n')
        for args in [('red','--to','green'),('blue','--to','green')]:
            self.cmd('cc-handover',*args,fail=True)
            self.assertIn('draft or unrecognised prompt',self.last_err)
        self.assertNotIn('send-text',self.log())
        self.assertFalse(self.trans.exists())
        put(self.home/'composer','❯ \n')
        self.cmd('cc-handover','red','--to','green')
        self.assertEqual(self.log().count('send-text'),1)

    def test_no_handover_into_a_draft(self):
        self.hook('Stop',last_assistant_message='next step')
        self.add_claude(13,'red')
        put(self.home/'composer','❯ half a thought\n')
        for args in [('red','--to','green'),('blue','--to','green')]:
            self.cmd('cc-handover',*args,fail=True)
            self.assertIn('draft or unrecognised prompt',self.last_err)
        self.assertNotIn('send-text',self.log())
        self.assertFalse(self.trans.exists())
        put(self.home/'composer','❯ \n')
        self.cmd('cc-handover','red','--to','green')
        self.assertEqual(self.log().count('send-text'),1)

    def test_a_gather_types_ccx_only_into_an_empty_prompt(self):
        self.add_claude(13,'red')
        self.add_claude(14,'gold')
        self.cmd('cc-handover','red','green','--to','gold')
        sent=self.log().count('send-text')
        put(self.home/'composer','❯ half a thought\n')
        gold=next(p for p in (self.cc/'sessions').iterdir() if '"gold"' in p.read_text())
        put(gold,{**json.loads(gold.read_text()),'status':'busy'})
        confirmed=self.cc/'fleet/gathered/14.confirmed'
        end=time.time()+20
        while not confirmed.exists() and time.time()<end:
            time.sleep(.1)
        self.assertTrue(confirmed.exists())
        time.sleep(2)
        self.assertEqual(self.log().count('send-text'),sent)
        put(self.home/'composer','❯ \n')
        end=time.time()+20
        while '!ccx' not in self.log() and time.time()<end:
            time.sleep(.1)
        self.assertEqual(self.log().count('-- !ccx'),1)

    def test_wrong_receiver_and_source_changed(self):
        self.hook('Stop',last_assistant_message='next step')
        self.cmd('cc-handover','blue','--to','green')
        e=json.loads(self.trans.read_text())
        # A prompt there is blocked and changes nothing, a turn still at work does
        self.hook('PostToolUse',tool_name='Bash')
        self.cmd('cc-codex','accept',e['token'],CLAUDE_CODE_SESSION_ID=self.claude,WEZTERM_PANE='12',fail=True)
        self.assertIn('source activity',self.last_err)
        self.assertIn('pending',self.trans.read_text())
        self.assertNotIn('kill-pane',self.log())

    def claude_transfer(self):
        source=self.add_claude(13,'red')
        self.cmd('cc-handover','red','--to','blue')
        return source,json.loads((self.root/'transfers'/source).read_text())

    def test_old_parked_source(self):
        # Readers expire a parked monitor after 30m. Live case: 31h old, row idle.
        source,e=self.claude_transfer()
        record=self.root/'transfers'/source
        e['created']-=4*3600
        put(record,e)
        state=self.cc/'wezterm-state/13'
        accept=('cc-codex','accept',e['token'])
        for stamp,reason in ((int(time.time()),'not stopped'),
                             (e['created']+60,'source restarted')):
            put(state,f'parked\t{stamp}\tmonitor\t{source}\n')
            self.cmd(*accept,CODEX_THREAD_ID=self.sid,fail=True)
            self.assertIn(reason,self.last_err)
        put(state,f'parked\t{e["created"]-60}\tmonitor\t{source}\n')
        self.cmd(*accept,CODEX_THREAD_ID=self.sid)
        self.assertIn('accepted',record.read_text())

    def test_closed_source_pane(self):
        source,e=self.claude_transfer()
        put(self.cc/'wezterm-state/13',f'working\t{e["created"]-100}\t\t{source}\n')
        put(self.home/'panes',[p for p in json.loads((self.home/'panes').read_text()) if p['pane_id']!=13])
        accept=('cc-codex','accept',e['token'])
        self.cmd(*accept,CODEX_THREAD_ID=self.sid,fail=True)
        self.assertIn('source still registered',self.last_err)
        next(p for p in (self.cc/'sessions').iterdir() if source in p.read_text()).unlink()
        self.assertEqual((self.cc/'wezterm-sessions/13').read_text().strip(),source)
        self.cmd(*accept,CODEX_THREAD_ID=self.sid)
        self.assertIn('accepted',(self.root/'transfers'/source).read_text())

    def test_claude_closure(self):
        sid=self.add_claude(13,'red')
        gathered=self.cc/'fleet/gathered/13'
        put(gathered,f'12\t{self.claude}\tgreen\t1\n')
        put(gathered.with_suffix('.receiver'),sid+'\n')
        self.cmd('ccx',WEZTERM_PANE='13',fail=True)
        self.assertFalse(self.log())
        put(gathered.with_suffix('.confirmed'),sid+'\n')
        for f in (self.cc/'sessions').iterdir():
            if json.loads(f.read_text())['name']=='green':
                f.unlink()
        self.cmd('ccx',WEZTERM_PANE='13')
        self.assertFalse(self.log())

    def test_claude_busy_and_lua(self):
        f=next((self.cc/'sessions').iterdir())
        put(f,{**json.loads(f.read_text()),'status':'busy'})
        put(self.cc/'wezterm-state/12',f'errored\t{int(time.time())}\trefused\t{self.claude}\n')
        self.assertIn('green\tbusy',self.cmd('cc-roster'))
        self.assertIn('green\tbusy',self.cmd('cc-fleet','--fresh','--tsv'))
        self.assertIn('green\tbusy',self.cmd('cc-board','--tsv','--all'))
        self.cmd('cc-roster','--digest')
        if not Path('/usr/bin/wezterm').exists():
            self.skipTest('Lua fixture needs Linux WezTerm')
        lua=(REPO/'wezterm.lua').read_text()
        def block(sig):
            start=lua.index('local function '+sig+'(')
            return lua[start:lua.index('\nend\n',start)+5]
        put(self.home/'workspace/one.json.bak','{}')
        put(self.home/'workspace/two.json.tmp','{}')
        put(self.home/'live_workspaces.bak','one\ntwo\n')
        snippet=f"""
local wezterm=require('wezterm')
local digest={{read_at=0}}
local digest_path='{self.cc}/cache/fleet-digest'
local pane_state_dir='{self.cc}/wezterm-state'
local context_dir='{self.cc}/cache/context'
local CACHE_TTL=3600
local resurrect={{state_manager={{save_state_dir='{self.home}/'}}}}
local closed_ws={{}}
{lua[lua.index('function closed_ws.staging('):lua.index('function closed_ws.read_lines(')]}
local function memo_per_second(fn) return fn end
{block('digest_rows')}
{lua[lua.index('local FRESH_SECONDS ='):lua.index('local function pane_status(')]}
{block('pane_status')}
{block('saved_workspace_names')}
{block('tab_has_live_claude')}
assert(digest_rows()['11'].codex == 'blue')
assert(pane_status({{pane_id=12}},false)=='working')
digest.rows['12'].status='idle'
assert(pane_status({{pane_id=12}},false)=='errored')
assert(table.concat(saved_workspace_names(),',')=='one,two')
local p={{pane_id=function() return 15 end,get_foreground_process_info=function() return nil end}}
assert(tab_has_live_claude({{panes=function() return {{p}} end}}))
wezterm.log_info('fixtures passed')
return {{}}
"""
        config=self.home/'fixture.lua'
        put(config,snippet)
        result=subprocess.run(['/usr/bin/wezterm','--config-file',config,'ls-fonts'],env=self.env,
                              cwd=self.home, capture_output=True,text=True,timeout=8)
        self.assertIn('fixtures passed',result.stderr,result.stderr)

    def cli(self, pane, *args, name=''):
        pid,fd=pty.fork()
        if not pid:
            os.chdir(self.home)
            code='import ctypes;ctypes.CDLL(None).prctl(15,b"codex",0,0,0);print("ready",flush=True);input()'
            os.execve('/usr/bin/python3',['codex','-c',code,*args],
                      {**self.env,'WEZTERM_PANE':str(pane),'CC_CODEX_NAME':name})
        def cleanup():
            os.write(fd,b'\n')
            os.waitpid(pid,0)
            os.close(fd)
        self.addCleanup(cleanup)
        self.assertIn(b'ready',os.read(fd,128))

    def test_workspace_picker(self):
        put(self.root/'titles'/self.sid, 'Check split focus\n')
        self.cli(21,'resume','--last')
        self.cli(27,'--','--no-daemon')
        self.cli(28,'--remote','unix://dummy')
        self.cli(29,'--no-daemon')
        self.cli(22,'--no-daemon','exec','private prompt',name='nightly')
        self.cli(25,'app-server')
        self.cli(11,'--no-daemon',name='blue')
        self.cli(23,'-m','test','e','-')
        put(self.cc/'wezterm-state/26',f'working\t{int(time.time())}\t\t{self.sid}\n')
        self.cmd('cc-roster','--digest')
        text=(self.cc/'cache/fleet-digest').read_text()
        self.assertIn('#picker\t21\tinteractive',text)
        self.assertIn('#picker\t23\texec',text)
        self.assertNotIn('private prompt',text)
        self.assertIn('#codex-mode\t27\tdefault',text)
        self.assertIn('#codex-mode\t28\tremote',text)
        self.assertIn('#codex-mode\t29\tno-daemon',text)
        self.assertNotIn('unix://dummy',text)
        panes = json.loads((self.home/'panes').read_text())
        put(self.home/'panes',panes+[{**panes[0],'pane_id':27}])
        self.assertIn('shared server possible',self.cmd('cc-codex','status'))
        self.assertNotIn('#picker\t25',text)
        self.assertNotIn('nightly',self.cmd('cc-roster'))
        self.cmd(REPO/'bin/wz','send','21','unsafe',fail=True)
        self.assertFalse(self.log())
        if not Path('/usr/bin/wezterm').exists():
            self.skipTest('Lua fixture needs Linux WezTerm')
        lua=(REPO/'wezterm.lua').read_text()
        def block(sig):
            start=lua.index('local function '+sig+'(')
            return lua[start:lua.index('\nend\n',start)+5]
        parts=[lua[lua.index('function closed_ws.staging('):lua.index('function closed_ws.read_lines(')],
               block('digest_rows'),lua[lua.index('local UNINFORMATIVE ='):lua.index('-- dropped to keep')],
               *(block(f) for f in ('is_working','has_claude_glyph','is_ascii_alnum','strip_glyph')),
               block('pane_label'),
               lua[lua.index('local FRESH_SECONDS ='):lua.index('local function pane_status(')],
               block('pane_status'),block('fleet_pad'),lua[lua.index('local NEED ='):].splitlines()[0],
               lua[lua.index('local WS_STATES ='):lua.index('---One dir per workspace:')],
               lua[lua.index('function digest.workspace_chat'):lua.index('-- LEADER+X deletes')]]
        config=self.home/'picker.lua'
        put(config,(REPO/'tests/picker.lua').read_text().replace('-- INSERT','\n'.join(parts)))
        result=subprocess.run(['/usr/bin/wezterm','--config-file',config,'ls-fonts'],env=self.env,
                              cwd=self.home, capture_output=True,text=True,timeout=8)
        self.assertIn('picker fixtures passed',result.stderr,result.stderr)

    def coord(self, *args, sid=None, pane=11, claude=False, fail=False):
        self.cmd('cc-roster','--digest')
        env={'CLAUDE_CODE_SESSION_ID' if claude else 'CODEX_THREAD_ID':sid or self.sid}
        return self.cmd('cc-codex','coord',*args,WEZTERM_PANE=str(pane),fail=fail,**env)

    def extra_codex(self, pane, name):
        with self.codex_session(pane, name) as sid:
            return sid

    @contextlib.contextmanager
    def codex_session(self, pane, name):
        old=self.env,self.sid,self.pipe,self.rollout
        self.env={**self.env,'WEZTERM_PANE':str(pane),'CC_CODEX_NAME':name}
        self.sid=sid=str(uuid.uuid4())
        self.rollout=self.rollout.with_name('rollout-test-'+sid+'.jsonl')
        put(self.rollout,json.dumps(dict(type='session_meta',payload=dict(id=sid)))+'\n')
        _,self.pipe=self.terminal('codex')
        self.hook('SessionStart')
        try:
            yield sid
        finally:
            self.env,self.sid,self.pipe,self.rollout=old

    def coord_mux(self):
        # Make a spawn allocate a fresh visible tab. No calls reach the real mux.
        put(self.bin/'wz',f'''#!/bin/bash
case $1 in
send|last) exec "{REPO}/bin/wz" "$@" ;;
*) echo "$@" >>"$HOME/notifications" ;;
esac
''')
        put(self.home/'panes',[p for p in json.loads((self.home/'panes').read_text()) if p['pane_id']!=14])
        script=self.bin/'wzcli'
        # Coordinator fixtures model an idle receiver acknowledging Enter.
        # tests/send.py separately drives real hook transitions and lost input.
        mux = script.read_text().replace('   [[ $1 != spawn', '''   if [[ $4 == --no-paste ]]; then
       live="$HOME/.codex/fleet/live/$3.json"
       sid=$(cat "$HOME/.claude/wezterm-sessions/$3")
       if [[ -f $live ]]; then
           rec="$HOME/.codex/fleet/records/$sid.json"
           jq '.statusUpdatedAt += 1' "$rec" >"$rec.tmp" && mv "$rec.tmp" "$rec"
       else
           live=$(grep -l "$sid" "$HOME"/.claude/sessions/*.json)
       fi
       jq '.statusUpdatedAt += 1' "$live" >"$live.tmp" && mv "$live.tmp" "$live"
   fi
   [[ $1 != spawn''')
        put(script,mux.replace('|| echo 14','''|| {
       jq '. + [ (.[0] | .pane_id=14 | .tab_id=4) ]' "$HOME/panes" >"$HOME/next"
       mv "$HOME/next" "$HOME/panes"
       echo 14
   }'''))

    def test_coordinator_cycle(self):
        self.coord_mux()
        old=self.add_claude(13,'meiosim-coord')
        put(self.home/'docs/TEAM.md','Coordinator: `meiosim-coord`\n| green | engine | src/core |')
        put(self.home/'docs/PLAN.md','Goal M1')
        put(self.home/'docs/notes/meiosim-coord/state.md','## Now\nBaseline blocked')
        put(self.home/'docs/notes/green/state.md','Work in progress')
        put(self.home/'docs/plan/decisions.md','J4 keep corpus')
        put(self.home/'docs/redesign/plan.md','Redesign first')
        put(self.home/'docs/plan/data.md','D1 check')
        self.coord('takeover','--goal','redesign','--vacant',fail=True)
        self.cmd('cc-handover','meiosim-coord','--to','blue')
        e=json.loads((self.root/'transfers'/old).read_text())
        self.cmd('cc-codex','accept',e['token'],CODEX_THREAD_ID=self.sid)
        self.assertIn('test task',self.coord('review'))
        self.coord('takeover','--goal','redesign')
        review=self.coord('review')
        for item in ('Baseline blocked','Goal M1','green | engine','Work in progress','J4 keep corpus',
                     'Redesign first','D1 check','test task','green (claude','blue (codex'):
            self.assertIn(item,review)
        self.coord('takeover','--vacant',sid=self.claude,pane=12,claude=True,fail=True)
        self.coord('update','Decision J4 confirmed')
        self.coord('plan','core','green','Check src/core')
        self.assertIn('Ownership engine | src/core',self.coord('status'))
        self.coord('plan','dup','green','Second task',fail=True)
        self.coord('plan','data','meiosim-data','Check corpus')
        before=self.log()
        self.coord('dispatch','core','--existing','--dry-run')
        self.coord('dispatch','data','--new','codex','--dry-run')
        self.assertEqual(before,self.log())
        self.coord('dispatch','core','--existing')
        self.coord('dispatch','core','--existing',fail=True)
        self.assertEqual(self.log().count('send-text'),4)
        ledger=self.home/'docs/notes/.fleet-coordinator.json'
        def attempt(key):
            return json.loads(ledger.read_text())['tasks'][key]['attempt']
        green=dict(sid=self.claude,pane=12,claude=True)
        failed=attempt('core')
        self.coord('result','core',failed,'done','forged',fail=True)
        self.coord('result','core',failed,'failed','Missing fixture',**green)
        self.coord('resolve','core','Regenerated fixture')
        self.coord('dispatch','core','--existing')
        self.coord('result','core',failed,'done','late answer',**green,fail=True)
        self.coord('result','core',attempt('core'),'done','core checked',**green)
        self.coord('verify','core','--','test','-f','core.out',fail=True)
        self.assertIn('exit 1',self.coord('status'))
        self.coord('resolve','core','Worker corrected output')
        self.coord('dispatch','core','--adopt')
        put(self.home/'core.out','expected')
        self.coord('result','core',attempt('core'),'done','see core.out',**green)
        self.coord('verify','core','--','grep','-qx','expected','core.out')
        self.coord('dispatch','data','--new','codex')
        self.assertIn('move-pane-to-new-tab --pane-id 14 --window-id 1',self.log())
        self.assertIn('CC_CODEX_NAME=meiosim-data',self.log())
        worker=self.extra_codex(14,'meiosim-data')
        data_args=dict(sid=worker,pane=14)
        self.coord('result','data',attempt('data'),'progress','D1 half complete',**data_args)
        self.hook('PreCompact')
        self.assertIn('D1 half complete',(self.root/'checkpoints'/(self.sid+'.before.md')).read_text())
        self.assertIn('Coordinator',self.hook('PostCompact'))
        self.hook('Stop',last_assistant_message='data outstanding')
        self.hook('SessionEnd')
        self.assertIn('D1 half complete',self.hook('SessionStart'))
        self.hook('Stop',last_assistant_message='data outstanding')
        self.coord('dispatch','data','--new','codex',fail=True)
        panes=json.loads((self.home/'panes').read_text())
        put(self.home/'panes',panes+[{**panes[0],'pane_id':15}])
        successor=self.extra_codex(15,'blue-next')
        leader=dict(sid=successor,pane=15)
        self.cmd('cc-handover','blue','--to','blue-next')
        e=json.loads(self.trans.read_text())
        self.assertIn('D1 half complete',Path(e['path']).read_text())
        self.coord('update','racing',fail=True)
        self.coord('takeover',**leader,fail=True)
        self.cmd('cc-mail','send','blue','one more row')
        self.assertIn('1 unread message came',self.cmd(
            'cc-codex','accept',e['token'],CODEX_THREAD_ID=successor,WEZTERM_PANE='15'))
        self.assertIn('one more row',self.cmd('cc-mail','read','--all',CODEX_THREAD_ID=successor))
        self.assertIn('Decision J4',self.coord('takeover',**leader))
        self.coord('update','stale',fail=True)
        self.coord('dispatch','data','--new','codex',**leader,fail=True)
        put(self.home/'report.txt','pass')
        self.coord('result','data',attempt('data'),'done','see report.txt',**data_args)
        self.coord('verify','data','--','grep','-qx','pass','report.txt',**leader)
        report=self.coord('report',**leader)
        self.assertEqual(report.count('[verified]'),2)
        self.assertIn('2/2 verified',(self.cc/'fleet/notes.tsv').read_text())
        self.assertIn(successor,(self.home/'docs/notes/meiosim-coord/fleet-status.md').read_text())
        self.assertEqual(self.log().count('spawn '),1)
        self.assertNotIn('kill-pane',self.log())

    def test_coordinator_recovery(self):
        self.coord_mux()
        self.coord('takeover','--goal','recover','--vacant')
        self.coord('plan','review','tester','review')
        self.coord('dispatch','review','--new','claude')
        self.assertIn('--name tester',self.log())
        self.assertNotIn('--permission-mode default',self.log())
        self.assertIn('--dangerously-skip-permissions',self.log())
        self.coord('resolve','review','gone','--stopped',fail=True)
        put(self.home/'panes',json.loads((self.home/'panes').read_text())[:-1])
        self.coord('resolve','review','confirmed gone','--stopped')
        put(self.home/'fail','')
        self.coord('dispatch','review','--new','claude',fail=True)
        self.coord('dispatch','review','--new','claude',fail=True)
        self.assertIn('uncertain',self.coord('status'))
        self.assertEqual(self.log().count('spawn '),2)
        self.coord('resolve','review','missing acknowledgement',fail=True)
        self.coord('resolve','review','no pane after failed spawn','--stopped')
        self.assertIn('[planned]',self.coord('status'))

    def test_coordinator_collect(self):
        self.coord_mux()
        leader=dict(sid=self.claude,pane=12,claude=True)
        self.coord('takeover','--goal','collect','--vacant',**leader)
        self.coord('plan','checking','blue','check fixture',**leader)
        self.coord('dispatch','checking','--adopt',**leader)
        self.coord('collect','checking','done',fail=True,**leader)
        self.hook('Stop',last_assistant_message='')
        self.coord('collect','checking','done',fail=True,**leader)
        self.hook('Stop',last_assistant_message='ready for checks')
        report=self.coord('collect','checking','done',**leader)
        self.assertIn('ready for checks',report)
        self.assertNotIn('[verified]',report)
        self.assertFalse(self.log())

    def test_coordinator_dead_restart(self):
        self.coord('takeover','--goal','continue','--vacant')
        self.coord('plan','checking','green','finish checking')
        self.coord('dispatch','checking','--adopt')
        self.hook('Stop',last_assistant_message='resume checking')
        self.hook('SessionEnd')
        leader=dict(sid=self.extra_codex(13,'resume'),pane=13)
        self.coord('takeover','--vacant','--goal','steal',**leader,fail=True)
        self.cmd('cc-handover',self.sid,'--to','resume')
        e=json.loads(self.trans.read_text())
        self.cmd('cc-codex','accept',e['token'],CODEX_THREAD_ID=leader['sid'],WEZTERM_PANE='13')
        self.assertIn('finish checking',self.coord('takeover',**leader))
        self.coord('dispatch','checking','--existing',**leader,fail=True)
        self.assertEqual(self.log().count('send-text'),1)

    def test_coordinator_guard(self):
        self.coord_mux()
        self.coord('takeover','--goal','safety','--vacant')
        self.coord('plan','job','green','compile')
        put(self.cc/'fleet/hold'/self.claude,'waiting')
        self.coord('dispatch','job','--existing',fail=True)
        (self.cc/'fleet/hold'/self.claude).unlink()
        panes=json.loads((self.home/'panes').read_text())
        panes[1]['workspace']='other'
        put(self.home/'panes',panes)
        self.coord('dispatch','job','--existing',fail=True)
        self.coord('dispatch','job','--new','claude',fail=True)
        panes[1]['workspace']='test'
        put(self.home/'panes',panes)
        put(self.home/'docs/TEAM.md','| green | engineering | src/ |')
        self.coord('dispatch','job','--existing',fail=True)
        self.coord('resolve','job','checked new scope')
        self.assertFalse(self.log())
        put(self.home/'fail','')
        self.coord('dispatch','job','--existing',fail=True)
        self.coord('dispatch','job','--existing',fail=True)
        self.coord('dispatch','job','--adopt')
        self.assertEqual(self.log().count('send-text'),1)

    def test_install_updates_old_fleet_guidance(self):
        guide = self.home/'.codex/AGENTS.md'
        marker = '<!-- wezterm-fleet -->'
        personal = '<!-- personal -->\nKeep my instructions.\n'
        put(guide, 'Preamble\n\n' + marker + '\nUse wz send --enter NAME TEXT.\n\nOld block.\n\n'
            + personal + '\n' + (REPO/'fleet/coordinator.md').read_text())
        self.cmd('cc-codex', 'install')
        after = guide.read_text()
        self.assertEqual(after.count(marker), 1)
        self.assertNotIn('--enter NAME TEXT', after)
        self.assertNotIn('Old block.', after)
        self.assertIn('wz send --receipt NAME "text"', after)
        self.assertIn('wz wait NAME --state finished', after)
        self.assertTrue(after.startswith('Preamble\n\n'))
        self.assertIn(personal, after)
        self.cmd('cc-codex', 'install')
        self.assertEqual(guide.read_text(), after)

    def test_install(self):
        config=self.home/'.codex/hooks.json'
        settings=self.cc/'settings.json'
        custom={'type':'prompt','prompt':'existing'}
        obj={'hooks':{'Stop':[{'hooks':[custom]}]}}
        for file in (config,settings):
            put(file,obj)
        (self.bin/'codex').symlink_to('/usr/bin/true')
        # Standard setup only in this isolated HOME. Never enable sync.
        for _ in range(2):
            self.cmd(REPO/'setup.sh')
        for file in (config,settings):
            groups=json.loads(file.read_text())['hooks']['Stop']
            self.assertEqual(groups[0]['hooks'][0],custom)
            self.assertEqual(len(groups),2)
        self.assertEqual((self.home/'.codex/AGENTS.md').read_text().count('<!-- wezterm-fleet -->'),1)


    def test_codex_receipt(self):
        self.cmd('cc-handover','green','--to','blue')
        e=json.loads((self.root/'transfers'/self.claude).read_text())
        self.assertIn('test task',Path(e['path']).read_text())
        self.cmd('cc-codex','accept',e['token'],CODEX_THREAD_ID=self.sid)
        self.cmd('cc-codex','accept',e['token'],CODEX_THREAD_ID=self.sid,fail=True)
        self.assertIn('accepted',self.cmd('cc-codex','status'))
        self.assertEqual(self.log().count('send-text'),2)

    def test_failed_workspace_lookup(self):
        put(self.bin/'wezterm','#!/bin/sh\n[ "$3" = list ] && exit 2\necho "$@" >>"$HOME/actions"\n')
        (self.bin/'wezterm').chmod(0o755)
        self.cmd(REPO/'bin/wzcli','kill-pane','--pane-id','11',WZCLI_TIMEOUT='1',fail=True)
        self.assertFalse(self.log())

    def test_notification_failure(self):
        if 'microsoft' not in Path('/proc/sys/kernel/osrelease').read_text().lower():
            self.skipTest('WSL only')
        (self.bin/'wezterm').symlink_to('/usr/bin/false')
        self.cmd(REPO/'bin/wz','notify','--quiet','--pane','11','--','test','say "hello"')
        for _ in range(50):
            if (self.cc/'cache/notify-errors').exists():
                break
            time.sleep(.02)
        self.assertIn('say "hello"',(self.cc/'cache/notify-log').read_text())
        self.assertIn('Windows toast failed',(self.cc/'cache/notify-errors').read_text())

    def test_stale_pid(self):
        path=self.root/'live/11.json'
        put(path,{**json.loads(path.read_text()),'birth':'0'})
        self.cmd('cc-roster','--sid','blue',fail=True)
        self.cmd(REPO/'bin/wz','send','11','message',fail=True)
        self.assertFalse(self.log())

    def test_fork_and_relaunch(self):
        self.cmd('cc-spawn','--codex','--fork',self.sid,'--tab','--effort','max')
        self.assertIn('model_reasoning_effort=max fork '+self.sid,self.log())
        self.cmd('cc-spawn','--codex','--resume',self.sid,'--tab',fail=True)
        self.assertEqual(self.log().count('spawn '),1)


    def test_queued_switch_expiry(self):
        put(self.cc/'accounts',f'default {self.cc} - *\nsecond {self.home}/second -\n')
        put(self.cc/'cache/context'/self.claude,'10\t200000\t1\t1\n')
        queue=self.cc/'fleet/switch'/self.claude
        put(queue,'second\t0\tgreen\t1\tfalse\n')
        self.cmd('cc-account','switch','--watch')
        self.assertFalse(queue.exists())
        self.assertIn('Switch dropped',(self.home/'notifications').read_text())
        self.assertFalse(self.log())

    def test_quoted_claude_notification(self):
        script=REPO/'hooks/wezterm-pane-state.sh'
        msg='build "beta" finished'
        payload=json.dumps(dict(message=msg,notification_type='push_notification',session_id=self.claude))
        pid,fd=pty.fork()
        if not pid:
            subprocess.run([script,'notify'],input=payload,text=True,env={**self.env,'WEZTERM_PANE':'12'})
            time.sleep(.2)
            os._exit(0)
        os.waitpid(pid,0)
        os.close(fd)
        self.assertIn(msg,(self.home/'notifications').read_text())


class OwnerlessServers(unittest.TestCase):
    """cc-fleet's orphan list, from planted lsof and ps output."""
    def test_ssh_domain_pane_owns_its_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Path(tmp)
            put(h/'bin/lsof', '#!/bin/bash\nif [[ $* == *cwd* ]]; then\n'
                f'printf "p500\\nn{h}/proj\\np900\\nn{h}/old\\n"\nelse\n'
                'printf "p500\\nn127.0.0.1:46139\\nTST=LISTEN\\n'
                'p900\\nn127.0.0.1:5000\\nTST=LISTEN\\n"\nfi\n')
            # a Codex under the WSL-SSH session that serves its pane, and a node nothing owns
            put(h/'bin/ps', '#!/bin/bash\nprintf "%s\\n" "1 0 08:00:00 systemd" '
                '"223 1 07:25:37 sshd" "2630642 223 58:00 sshd" "2630816 2630642 58:00 sshd" '
                '"500 2630816 56:38 codex" "900 1 05:00:00 node"\n')
            for f in ('lsof', 'ps'):
                (h/'bin'/f).chmod(0o755)
            fn = subprocess.check_output(['sed', '-n', '/^ownerless_servers()/,/^}/p',
                                          REPO/'bin/cc-fleet'], text=True)
            out = subprocess.run(['bash', '-c', fn + 'ownerless_servers'], text=True,
                                 capture_output=True, check=True,
                                 env=dict(HOME=str(h), PATH=f'{h}/bin:/usr/bin:/bin')).stdout
            self.assertRegex(out, r'(?m)^\s*900 ')
            self.assertNotIn('223', out)
            self.assertNotIn('codex', out)


if __name__=='__main__':
    unittest.main(verbosity=2)
