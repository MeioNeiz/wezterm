"""The coordinator's ledger with T3 agents: leader, workers, handover and continuation, on the
isolated T3 of t3_agents.py. A project of its own per test, as a project has one ledger.
python3 -B tests/t3_coord.py [part of a test's name]..."""
import json
import subprocess
import sys
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from t3_agents import Agents, Both
from t3_server import Terminal, enter, new_id, wait_until

NATIVE = r'''#!/bin/bash
printf '{"sessionId":"%s","pid":%s,"name":"%s","cwd":"%s","status":"idle","statusUpdatedAt":%s,"startedAt":%s}' \
    "$1" $$ "$3" "$4" $(date +%s000) $(date +%s000) >"$HOME/.claude/sessions/$$.json"
echo "$1" >"$HOME/.claude/wezterm-sessions/$2"
while :; do sleep 1; done
'''


# Each new pane is one more in the workspace
WZCLI = r'''#!/bin/bash
case $1 in
list) cat "$HOME/panes" ;;
spawn | split-pane)
    echo "$*" >>"$HOME/mux.log"
    exec 9>"$HOME/panes.lock"; flock 9
    jq '. + [.[0] | .pane_id = 77 + ($n | tonumber) | .tab_id = .pane_id]' \
        --arg n "$(jq length "$HOME/panes")" "$HOME/panes" >"$HOME/panes.new"
    mv "$HOME/panes.new" "$HOME/panes"
    jq '.[-1].pane_id' "$HOME/panes" ;;
*) echo "$*" >>"$HOME/mux.log" ;;
esac
'''


class Coord(Agents):
    @classmethod
    def begin(cls):
        Agents.begin()
        (Agents.home/'.claude/bin/wzcli').write_text(WZCLI)
        # One pane per test: they run together, and a pane shows one thread
        panes = json.loads((Agents.home/'panes').read_text())
        (Agents.home/'panes').write_text(json.dumps(
            panes + [dict(panes[0], pane_id=p, tab_id=p) for p in (33, 34)]))

    def setUp(self):
        name = self.name = 'p' + uuid.uuid4().hex[:6]
        self.root = self.server.root/name
        (self.root/'docs/notes').mkdir(parents=True)
        # Roster names are for all projects together
        (self.root/'CLAUDE.md').write_text(f'Coordinator: {name}\n')
        subprocess.run(['git', 'init', '-q', self.root], check=True)
        subprocess.run(['t3', 'project', 'add', self.root], check=True, stdout=subprocess.DEVNULL)
        self.assertTrue(wait_until(lambda: self.find_project(), 10))
        self.path = self.root/'docs/notes/.fleet-coordinator.json'

    def find_project(self):
        from t3_link import asking
        with asking() as t3:
            self.project = next((p['id'] for p in t3.shell.projects.values()
                                 if p['workspaceRoot'] == str(self.root)), None)
        return self.project

    def agent(self, title, codex=False, text='hello'):
        got = self.server.client.call('orchestration.launchThread', {
            'commandId': new_id(), 'projectId': self.project, 'title': title,
            'creationSource': 'web', 'modelSelection': {
                'instanceId': 'codex' if codex else 'claudeAgent',
                'model': self.server.codex_model() if codex else 'claude-opus-5-6'},
            'runtimeMode': 'full-access', 'interactionMode': 'default',
            'workspaceStrategy': {'type': 'root'},
            'initialMessage': {'messageId': new_id(), 'text': text, 'attachments': []}})
        return self.done(self.server.watch(got['threadId']))

    def coord(self, t, words, rc=0):
        out = self.does(t, f'cc-codex coord {words}')
        self.assertIn(f'rc {rc}', out)
        return out

    def outside(self, *args, rc=0, pane='21', **env):
        r = subprocess.run([self.home/'.claude/bin/cc-codex', 'coord', *args], text=True, cwd=self.root,
                           capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                           env={**self.server.env, 'WEZTERM_PANE': pane,
                                'PATH': f"{self.home}/.claude/bin:{self.server.env['PATH']}", **env})
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def ledger(self):
        return json.loads(self.path.read_text())

    def task(self, key='audit'):
        return self.ledger()['tasks'][key]

    def change(self, **fields):
        s = self.ledger()
        s['tasks']['audit'].update(fields)
        self.path.write_text(json.dumps(s))

    def team(self, n, codex_leads=False):
        lead = self.agent(self.name, codex_leads)
        worker = self.agent(self.name + ' worker', not codex_leads)
        ui = self.pane(n, lead)
        self.coord(lead, "takeover --vacant --goal 'test the fixture'")
        self.coord(lead, f"plan audit {self.name}-worker 'inspect the fixture'")
        return lead, worker, ui

    def got(self, t, words):
        return sum(words in x for x in self.heard(t))


class Round(Coord):
    def whole_job(self, codex_leads, n):
        lead, worker, ui = self.team(n, codex_leads)
        self.assertEqual((self.ledger()['leader'], self.ledger()['thread']), (lead.sid(), lead.id))
        # No pane has ever shown the worker
        self.coord(lead, 'dispatch audit --existing')
        task = self.task()
        self.assertEqual((task['state'], task['sid'], task['thread'], task['pane']),
                         ('assigned', worker.sid(), worker.id, '-'))
        self.assertEqual(task['provider'], 'claude' if codex_leads else 'codex')
        self.assertTrue(wait_until(lambda: self.got(worker, task['attempt']), 10))
        self.done(worker)
        self.assertIn('assignment already reserved', self.coord(lead, 'dispatch audit --existing', 1))
        self.assertIn('wrong reporter', self.coord(worker, "result audit nonsense done 'x'", 1))
        self.assertIn('only the recorded leader', self.coord(worker, "update 'x'", 1))
        self.coord(worker, f"result audit {task['attempt']} progress 'half'")
        # The leader's pane goes, its work goes on
        ui.close(15)
        self.coord(worker, f"result audit {task['attempt']} done 'all checked'")
        self.assertIn('all checked', self.coord(lead, 'status'))
        self.coord(lead, 'verify audit -- true')
        self.assertEqual(self.task()['state'], 'verified')
        self.assertEqual(self.got(worker, task['attempt'] + ' progress|done'), 1)
        self.assertEqual(self.mux('send-text'), '')

    def test_claude_leads_codex(self):
        self.whole_job(False, 21)

    def test_codex_leads_claude(self):
        self.whole_job(True, 22)


class New(Coord):
    def switched(self, words):
        path = self.home/'.config/wezterm/t3-default'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(words)

    def test_the_switch_decides(self):
        lead = self.agent(self.name)
        ui = self.pane(33, lead)
        self.switched('claude codex')
        self.coord(lead, "takeover --vacant --goal 'new ones'")
        for kind in ('claude', 'codex'):
            self.coord(lead, f"plan {kind} {self.name}-{kind} 'inspect for {kind}'")
            self.coord(lead, f'dispatch {kind} --new {kind}')
            t = self.task(kind)
            self.assertEqual((t['state'], t['provider'], t['pane']), ('assigned', kind, str(max(
                p['pane_id'] for p in json.loads((self.home/'panes').read_text())))))
            worker = self.done(self.server.watch(t['thread']))
            self.assertEqual((t['sid'], self.got(worker, t['attempt'])), (worker.sid(), 1))
            # As its own shell would: the scripted Codex has no shell on the model a launch takes
            self.outside('result', kind, t['attempt'], 'done', 'seen', pane='', **{
                'T3CODE_THREAD_ID': worker.id, 'CODEX_THREAD_ID' if kind == 'codex' else
                'CLAUDE_CODE_SESSION_ID': worker.sid()})
            self.coord(lead, f'verify {kind} -- true')
            ui.close(9)
        self.coord(lead, f"plan again {self.name}-codex 'inspect twice'")
        self.assertIn('already present', self.coord(lead, 'dispatch again --new codex', 1))
        self.assertEqual(self.task('again')['state'], 'planned')
        self.switched('')
        out = self.coord(lead, f"plan last {self.name}-native 'inspect natively'; "
                         'cc-codex coord dispatch last --new codex')
        self.assertIn('assigned', out)
        self.assertEqual(self.task('last')['thread'], '')
        self.assertIn('codex', self.mux(f'{self.name}-native'))
        # T3 took the thread, and the prompt's fate is unknown: it can still be found and settled
        lost = self.agent(self.name + ' lost')
        spawn = self.home/'.claude/bin/cc-spawn'
        real = spawn.readlink()
        spawn.unlink()
        spawn.write_text(f"#!/bin/bash\nprintf '99\\t-\\tx\\t{lost.id}\\n'; exit 1\n")
        spawn.chmod(0o755)
        self.coord(lead, f"plan lost {self.name}-gone 'inspect'")
        self.coord(lead, 'dispatch lost --new claude', 1)
        spawn.unlink()
        spawn.symlink_to(real)
        t = self.task('lost')
        self.assertEqual((t['state'], t['thread'], t['sid']), ('uncertain', lost.id, ''))
        self.coord(lead, 'dispatch lost --existing')
        self.assertEqual((self.task('lost')['state'], self.task('lost')['sid']), ('assigned', lost.sid()))
        self.assertTrue(wait_until(lambda: self.got(lost, t['attempt']) == 1, 10))

    def test_a_launch_that_never_answered(self):
        lead, worker, _ = self.team(34)
        token = uuid.uuid4().hex
        self.change(state='uncertain', attempt=token, sid='', thread='', provider='codex',
                    pane='', before=[str(p) for p in range(21, 33)], since=int(time.time() * 1000))
        self.assertIn('T3 has a thread of that name',
                      self.coord(lead, "resolve audit --stopped 'no pane'", 1))
        self.assertIn('never got this', self.coord(lead, 'dispatch audit --adopt', 1))
        self.server.client.command('message.dispatch', threadId=worker.id, messageId=new_id(),
                                   text=f'your job, {token}', attachments=[], createdBy='user',
                                   dispatchMode={'type': 'queue_after_active'}, creationSource='web')
        self.done(worker)
        self.coord(lead, 'dispatch audit --adopt')
        self.assertEqual((self.task()['state'], self.task()['thread']), ('assigned', worker.id))


class Replies(Coord):
    def test_collect(self):
        lead, worker, _ = self.team(23, True)
        self.coord(lead, 'dispatch audit --existing')
        self.assertTrue(wait_until(lambda: self.got(worker, self.task()['attempt']), 10))
        self.done(worker)
        self.coord(lead, 'collect audit done')
        self.assertIn('Echo: ', self.task()['last_reply'])
        self.assertEqual(self.task()['state'], 'done')
        self.assertIn('no open attempt', self.coord(lead, 'collect audit done', 1))
        self.change(state='progress')
        self.assertIn('no fresh worker response', self.coord(lead, 'collect audit done', 1))
        # A failed turn is no completion
        self.server.client.command('message.dispatch', threadId=worker.id, messageId=new_id(),
                                   text='fail', attachments=[], createdBy='user',
                                   dispatchMode={'type': 'queue_after_active'}, creationSource='web')
        self.assertTrue(wait_until(lambda: worker.last_status() == 'failed', 20))
        self.assertRegex(self.coord(lead, 'collect audit done', 1), 'errored reply|did not finish')
        self.coord(lead, 'collect audit failed')
        self.assertIn('T3 turn failed', self.task()['last_reply'])

    def test_busy_or_held_worker(self):
        lead, worker, _ = self.team(24)
        hold = self.home/'.claude/fleet/hold'/worker.sid()
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text('x')
        self.assertIn('hold', self.coord(lead, 'dispatch audit --existing', 1))
        self.assertEqual(self.task()['state'], 'planned')
        hold.unlink()
        self.server.client.command('message.dispatch', threadId=worker.id, messageId=new_id(),
                                   text='run sleep 12', attachments=[], createdBy='user',
                                   dispatchMode={'type': 'queue_after_active'}, creationSource='web')
        self.assertTrue(wait_until(worker.active, 10))
        self.coord(lead, 'dispatch audit --existing', 1)
        self.assertEqual(self.task()['state'], 'planned')
        self.assertEqual(self.got(worker, 'assignment audit'), 0)

    def test_lost_answer(self):
        lead, worker, _ = self.team(25)
        token = uuid.uuid4().hex
        self.change(state='uncertain', attempt=token, sid=worker.sid(), thread=worker.id,
                    provider='codex', pane='-', before=[], since=int(time.time() * 1000))
        self.assertIn('T3 never got this', self.coord(lead, 'dispatch audit --adopt', 1))
        self.coord(lead, 'dispatch audit --existing')
        self.assertEqual((self.task()['state'], self.task()['attempt']), ('assigned', token))
        self.assertTrue(wait_until(lambda: self.got(worker, token), 10))
        for how in ('--existing', '--adopt'):
            self.change(state='uncertain')
            self.coord(lead, f'dispatch audit {how}')
            self.assertEqual(self.task()['state'], 'assigned')
        self.done(worker)
        self.assertEqual(self.got(worker, token), 1)


class Presence(Coord):
    def test_only_t3_says_a_worker_is_gone(self):
        lead, worker, _ = self.team(26)
        ui = self.pane(27, worker)
        self.coord(lead, 'dispatch audit --existing')
        self.assertEqual(self.task()['pane'], '27')
        self.done(worker)
        ui.close(9)
        self.assertNotIn('needs reconciliation', self.coord(lead, 'status'))
        self.assertIn('reconcile live', self.coord(lead, "resolve audit --stopped 'gone'", 1))
        self.server.client.command('thread.archive', threadId=worker.id)
        self.assertTrue(wait_until(
            lambda: 'archived or deleted' in self.coord(lead, 'status'), 15))
        end = time.time() + 40
        # Its process may outlive the thread by a moment
        while 'rc 0' not in (out := self.does(
                lead, "cc-codex coord resolve audit --stopped 'archived'")):
            self.assertLess(time.time(), end, out)
            time.sleep(2)
        self.assertEqual((self.task()['state'], self.task()['sid']), ('planned', ''))
        self.assertNotIn('thread', self.task())


class Lead(Coord):
    def test_continuation(self):
        for codex, n in ((False, 28), (True, 29)):
            with self.subTest(codex=codex):
                self.path.unlink(missing_ok=True)
                lead = self.agent(f'Boss {codex}', codex)
                ui = self.pane(n, lead)
                self.coord(lead, "takeover --vacant --goal 'go on'")
                self.assertIn('T3 has no continuation',
                              self.coord(lead, "step next ready --on-stop 'do it'", 1))
                self.coord(lead, "step next ready 'do it'")
                self.done(lead)
                words = 'Continue the authorised coordinator queue'
                self.assertIn('sent once', self.outside('watch', '--once', '--wake'))
                self.assertTrue(wait_until(lambda: self.got(lead, words) == 1, 10))
                self.done(lead)
                self.assertIn('no new action', self.outside('watch', '--once', '--wake'))
                s = self.ledger()
                s['wake']['state'] = 'uncertain'
                self.path.write_text(json.dumps(s))
                self.assertIn('uncertain wake', self.outside('watch', '--once', '--wake', rc=1))
                self.assertEqual(self.got(lead, words), 1)
                ui.close(9)

    def test_handover(self):
        lead, worker, ui = self.team(30, True)
        ui.close(9)
        heir, other = self.agent(self.name + ' next'), self.agent('Stranger')
        self.pane(31, heir)
        self.assertIn('require accepted handover', self.coord(heir, 'takeover', 1))
        brief = self.home/'brief.md'
        brief.write_text('brief')
        entry = dict(state='accepted', receiver=heir.sid(), thread=heir.id, pane='31',
                     cwd=str(self.root), names={lead.sid(): self.name}, path=str(brief))
        path = self.home/'.codex/fleet/transfers'/lead.sid()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry))
        self.assertRegex(self.coord(other, "takeover --vacant --goal 'mine'", 1), 'still (present|in T3)')
        self.coord(heir, 'takeover')
        s = self.ledger()
        self.assertEqual((s['leader'], s['thread'], list(s['tasks'])), (heir.sid(), heir.id, ['audit']))
        self.assertIn('held or transferred', self.coord(lead, "update 'still me'", 1))
        self.coord(heir, 'dispatch audit --existing')
        self.assertTrue(wait_until(lambda: self.got(worker, self.task()['attempt']), 10))

    def native(self, n):
        sid = str(uuid.uuid4())
        (self.home/'.claude/wezterm-sessions').mkdir(exist_ok=True)
        (self.home/'.claude/sessions').mkdir(exist_ok=True)
        cli = self.server.root/f'n{sid[:4]}'/'claude'
        cli.parent.mkdir()
        cli.write_text(NATIVE)
        cli.chmod(0o755)
        term = Terminal(command=[str(cli), sid, str(n), self.name, str(self.root)])
        self.addCleanup(lambda: term.code is None and term.close(9))
        self.assertTrue(wait_until((self.home/f'.claude/wezterm-sessions/{n}').exists, 5))
        path = self.home/f'.claude/projects/x/{sid}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"type":"user","message":{"content":"lead the shed"}}\n')
        return sid, term

    def passes_on(self, sid):
        path = self.home/f'.codex/fleet/transfers/{sid}'
        log = self.home/'.codex/fleet/into-t3.log'
        self.assertTrue(wait_until(lambda: path.exists() and json.loads(
            path.read_text())['state'] == 'accepted', 40), log.exists() and log.read_text())
        e = json.loads(path.read_text())
        heir = self.done(self.server.watch(e['thread']))
        self.coord(heir, 'takeover')
        s = self.ledger()
        self.assertEqual((s['leader'], s['thread'], list(s['tasks'])), (heir.sid(), heir.id, ['audit']))
        self.assertTrue(wait_until(lambda: 'done' in json.loads(path.read_text()), 10))
        return heir

    def test_handover_of_a_native_leader_into_t3(self):
        sid, term = self.native(33)
        me = dict(pane='33', CLAUDE_CODE_SESSION_ID=sid)
        self.outside('takeover', '--vacant', '--goal', 'mixed', **me)
        self.outside('plan', 'audit', self.name + '-worker', 'inspect', **me)
        self.sh('cc-handover', sid, '--new', '--t3', '--no-note')
        self.passes_on(sid)
        # As in every handover of a leader, its session stays
        self.assertNotIn('--pane-id 33', self.mux('kill-pane'))
        self.assertIsNone(term.code)
        self.outside('update', 'still me', rc=1, **me)

    def test_handover_of_a_t3_leader_by_itself(self):
        lead, worker, ui = self.team(34, True)
        self.assertIn('as soon as its turn ends',
                      self.does(lead, 'cc-handover --new --t3 --claude --no-note'))
        heir = self.passes_on(lead.sid())
        self.coord(heir, 'dispatch audit --existing')
        self.assertTrue(wait_until(lambda: self.got(worker, self.task()['attempt']), 10))

    def test_a_native_leader(self):
        sid = str(uuid.uuid4())
        (self.home/'.claude/wezterm-sessions').mkdir(exist_ok=True)
        cli = self.server.root/f'n{sid[:4]}'/'claude'
        cli.parent.mkdir()
        cli.write_text(NATIVE)
        cli.chmod(0o755)
        term = Terminal(command=[str(cli), sid, '32', self.name, str(self.root)])
        self.addCleanup(lambda: term.code is None and term.close(9))
        me = dict(pane='32', CLAUDE_CODE_SESSION_ID=sid)
        self.assertTrue(wait_until((self.home/'.claude/wezterm-sessions/32').exists, 5))
        worker = self.agent(self.name + ' worker')
        self.outside('takeover', '--vacant', '--goal', 'mixed', **me)
        self.assertEqual(self.ledger()['thread'], '')
        self.outside('plan', 'audit', self.name + '-worker', 'inspect', **me)
        self.outside('dispatch', 'audit', '--existing', **me)
        token = self.task()['attempt']
        self.assertTrue(wait_until(lambda: self.got(worker, token), 10))
        self.done(worker)
        self.coord(worker, f"result audit {token} done 'fine'")
        self.outside('verify', 'audit', '--', 'true', **me)
        self.assertEqual(self.task()['state'], 'verified')


class Down(Coord):
    """Alone and last: it stops the server for all"""
    def test_nothing_is_assumed(self):
        lead, worker, _ = self.team(21)
        self.coord(lead, 'dispatch audit --existing')
        self.done(worker)
        before = self.path.read_text()
        self.server.down()
        out = self.outside('status')
        self.assertIn('nothing assumed', out)
        self.assertNotIn('needs reconciliation', out)
        env = dict(T3CODE_THREAD_ID=lead.id, CLAUDE_CODE_SESSION_ID=lead.sid())
        for words in (('dispatch', 'audit', '--existing'), ('collect', 'audit', 'done'),
                      ('resolve', 'audit', '--stopped', 'x')):
            self.assertIn('nothing assumed', self.outside(*words, rc=1, **env))
        self.assertEqual(self.path.read_text(), before)


def main():
    words = sys.argv[1:]
    tests = [cls(name) for cls in (Round, New, Replies, Presence, Lead, Down)
             for name in unittest.defaultTestLoader.getTestCaseNames(cls)
             if not words or any(w in f'{cls.__name__}.{name}' for w in words)]

    def run(test):
        began, result = time.time(), unittest.TestResult()
        test.run(result)
        print(f'{test.id()} {time.time() - began:.0f}s', flush=True)
        return result

    with closing(Both()) as Agents.server:
        Coord.begin()
        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(run, [t for t in tests if not isinstance(t, Down)]))
        results += [run(t) for t in tests if isinstance(t, Down)]
    bad = [x for r in results for x in r.errors + r.failures]
    for test, text in bad:
        print(f'FAIL: {test}\n{text}')
    print(f'Ran {len(tests)} tests, {len(bad)} failed')
    sys.exit(bool(bad))


if __name__ == '__main__':
    enter()
    main()
