"""wz send submits like SendMessage, in the fake mux. Run with python3 -B tests/send.py."""
import json
import subprocess
import time
import unittest

import fleet
from fleet import REPO, put


class Send(unittest.TestCase):
    def setUp(self):
        f = self.f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def send(self, *args, wait='1'):
        f = self.f
        return subprocess.Popen([REPO/'bin/wz', 'send', *args], env={**f.env, 'WZ_SUBMIT_WAIT': wait},
                                cwd=f.home, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def enters(self):
        # bytes: text mode would read the CR's line ending as a newline
        log = self.f.home/'actions'
        return log.read_bytes().count(b'--no-paste -- \r\n') if log.exists() else 0

    def await_enter(self, count=1):
        for _ in range(500):
            if self.enters() >= count:
                return
            time.sleep(.01)
        self.fail('no Enter sent')

    def test_codex_receipt_is_its_prompt_hook(self):
        proc = self.send('blue', 'hello')
        self.await_enter()
        self.f.hook('UserPromptSubmit', prompt='hello')
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.f.log().count('send-text'), 2)
        self.assertEqual(self.enters(), 1)
        self.assertNotIn('Enter again', err)
        self.assertIn('submitted to blue', out)

    def test_claude_receipt_is_its_registry(self):
        f = self.f
        proc = self.send('green', 'hello')
        self.await_enter()
        reg = next((f.cc/'sessions').glob('*.json'))
        put(reg, {**json.loads(reg.read_text()), 'status': 'busy',
                  'statusUpdatedAt': int(time.time()*1000)})
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.enters(), 1)

    def test_lost_enter_is_retried_once_then_reported(self):
        proc = self.send('blue', 'hello')
        out, err = proc.communicate(timeout=15)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.enters(), 2)
        self.assertIn('Enter again', err)
        self.assertIn('sitting in its prompt', err)

    def test_second_enter_lands(self):
        proc = self.send('blue', 'hello')
        self.await_enter(2)
        self.f.hook('UserPromptSubmit', prompt='hello')
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, err)

    def test_paste_leaves_a_draft(self):
        proc = self.send('--paste', 'blue', 'draft')
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.f.log().count('send-text'), 1)
        self.assertIn('not sent', err)

    def test_idle_paste_uses_visible_rows_only(self):
        f = self.f
        mux = f.bin/'wzcli'
        self.assertFalse(mux.is_symlink())
        # The cursor is on row zero. An old empty prompt must never mask a draft.
        put(mux, mux.read_text().replace('get-text) ', '''get-text)
          [[ "$*" == *"--start-line 0 --end-line 39"* ]] || cat "$HOME/history"
          ''', 1))
        for old, current, allowed in [('❯ ', '❯ draft', False), ('output', '❯ ', True)]:
            put(f.home/'history', old + '\n\n')
            put(f.home/'composer', current + '\n')
            proc = self.send('--idle', '--paste', 'green', 'hello')
            out, err = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode == 0, allowed, err)
            self.assertEqual(f.log().count('send-text'), int(allowed))

    def test_idle_paste_requires_visible_cursor(self):
        panes = self.f.home/'panes'
        items = json.loads(panes.read_text())
        for size in ({}, {'rows': 0}):
            put(panes, [dict(item, size=size) for item in items])
            proc = self.send('--idle', '--paste', 'green', 'hello')
            _, err = proc.communicate(timeout=15)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('prompt not visible', err)
            self.assertNotIn('send-text', self.f.log())

    def test_busy_receiver_queues_without_waiting(self):
        self.f.hook('UserPromptSubmit', prompt='working')
        start = time.monotonic()
        proc = self.send('--enter', 'blue', 'also this', wait='5')
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.enters(), 1)
        self.assertIn('busy', out)
        self.assertIn('unconfirmed', out)
        self.assertLess(time.monotonic() - start, 4)

    def test_codex_confirmed_in_busy_turn(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='working')
        f.env.update(WEZTERM_PANE='12', CLAUDE_CODE_SESSION_ID=f.claude)
        proc = self.send('--receipt', 'blue', 'first\nsecond')
        self.await_enter()
        text = '[from green] first\nsecond'
        self.assertIn(text, f.log())
        f.hook('UserPromptSubmit', prompt=text)
        out, err = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, err)
        self.assertIn('confirmed by Codex UserPromptSubmit', out)
        self.assertNotIn('first', out + err)
        self.assertEqual(self.enters(), 1)

    def test_receipt_rejects_prior_or_other_prompt(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='[from blue] hello')
        proc = self.send('--receipt', 'blue', 'hello')
        self.await_enter()
        f.hook('PostToolUse')
        f.hook('UserPromptSubmit', prompt='')
        time.sleep(.25)
        self.assertIsNone(proc.poll(), 'blank prompt reused old receipt text')
        f.hook('UserPromptSubmit', prompt='different')
        out, err = proc.communicate(timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('no receipt', err)
        self.assertEqual(self.enters(), 1)

    def test_claude_confirmed_prompt_and_busy_attachment(self):
        f = self.f
        path = f.cc/'projects/test'/(f.claude+'.jsonl')
        text = '[from blue] hello'
        for row in [dict(type='user', message=dict(content=text)),
                    dict(type='attachment', attachment=dict(type='queued_command',
                                                            prompt=text))]:
            count = self.enters()
            proc = self.send('--receipt', 'green', 'hello')
            self.await_enter(count+1)
            self.assertIn(text, f.log())
            with path.open('a') as stream:
                stream.write(json.dumps(dict(row, sessionId=f.claude)))
                stream.flush()
                time.sleep(.15)
                self.assertIsNone(proc.poll())
                stream.write('\n')
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0, err)
            self.assertIn('confirmed by Claude', out)

    def test_a_name_typed_by_the_sender_is_not_there_twice(self):
        for typed in ('[from blue] ', '[from blue] [from blue] '):
            count = self.enters()
            proc = self.send('green', typed + 'hello [from blue] there')
            self.await_enter(count + 1)
            proc.communicate(timeout=15)
        self.assertEqual(self.f.log().count('[from blue] hello [from blue] there'), 2)
        self.assertNotIn('[from blue] [from blue]', self.f.log())

    def test_a_claim_to_be_another_agent_stays_in_sight(self):
        for other in ('green', 'nobody'):
            count = self.enters()
            proc = self.send('green', f'[from {other}] hello')
            self.await_enter(count + 1)
            proc.communicate(timeout=15)
            self.assertIn(f'[from blue] [from {other}] hello', self.f.log())

    def test_queue_is_distinct_from_read(self):
        f = self.f
        proc = self.send('--receipt', '--timeout', '3', 'green', 'check', wait='0')
        self.await_enter()
        with (f.cc/'projects/test'/(f.claude+'.jsonl')).open('a') as stream:
            print(json.dumps(dict(type='queue-operation', operation='enqueue',
                                  content='[from blue] check', sessionId=f.claude)),
                  file=stream)
        out, err = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, err)
        self.assertIn('not yet read', out)
        self.assertNotIn('confirmed', out)
        self.assertEqual(self.enters(), 1)

    def test_a_long_paste_is_stored_wrapped_and_still_a_receipt(self):
        f = self.f
        text = '[from blue] first\nsecond'
        wrapped = f'<pasted_content id="9bab">\n{text}\n</pasted_content id="9bab">'
        for row, said in (
                (dict(type='queue-operation', operation='enqueue', content=wrapped), 'not yet read'),
                (dict(type='user', message=dict(content=f'\n\n{wrapped}\n')), 'confirmed'),
                (dict(type='user', message=dict(content=f'his words {wrapped}')), 'confirmed'),
                (dict(type='user', message=dict(content=wrapped.replace('second', 'other'))), None)):
            count = self.enters()
            proc = self.send('--receipt', 'green', 'first\nsecond')
            self.await_enter(count + 1)
            with (f.cc/'projects/test'/(f.claude+'.jsonl')).open('a') as stream:
                print(json.dumps(dict(row, sessionId=f.claude)), file=stream)
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode == 0, bool(said), err)
            self.assertIn(said or 'no receipt', out + err)

    def test_never_into_a_half_written_prompt(self):
        f = self.f
        f.env['WZ_BOX_WAIT'] = '1'
        put(f.home/'composer', '❯ how does t3cod\n')
        for flags in ((), ('--receipt',), ('--paste',)):
            out, err = self.send(*flags, 'green', 'hello').communicate(timeout=15)
            self.assertIn('nothing sent: the prompt of green is not empty', err)
        self.assertNotIn('send-text', f.log())
        # Sent as soon as he has sent his
        f.env['WZ_BOX_WAIT'] = '15'
        proc = self.send('green', 'hello')
        time.sleep(1.5)
        self.assertNotIn('send-text', f.log())
        put(f.home/'composer', '❯ \n')
        self.await_enter()
        out, err = proc.communicate(timeout=15)
        self.assertIn('its prompt is empty again', out)
        # Another Enter would send what he types next
        self.assertEqual(self.enters(), 1)

    def test_a_terminal_command_killed_under_load(self):
        """Killed before or after its keys went in. Each goes in once"""
        f = self.f
        mux = f.bin/'wzcli'
        plain = mux.read_text()
        for step, landed in ((s, l) for s in ('paste', 'enter') for l in (False, True)):
            with self.subTest(step=step, landed=landed):
                for name in ('actions', 'composer', 'killed'):
                    (f.home/name).unlink(missing_ok=True)
                put(mux, plain.replace('#!/bin/bash\n', f'''#!/bin/bash
if [[ $1 == send-text ]]; then
    [[ $4 == --no-paste ]] && step=enter || step=paste
    if [[ $step == {step} && ! -f $HOME/killed ]]; then
        touch "$HOME/killed"; {'die=1' if landed else 'exit 124'}
    fi
    echo "$@" >>"$HOME/actions"
    [[ $step == enter ]] && echo '❯ ' >"$HOME/composer" || echo '❯ [from blue] hello' >"$HOME/composer"
    exit ${{die:+124}}
fi
''', 1))
                out, err = self.send('green', 'hello').communicate(timeout=15)
                self.assertIn('submitted to green', out, err)
                self.assertEqual((self.enters(), f.log().count('send-text')), (1, 2))

    def test_no_enter_into_a_dialog_that_just_opened(self):
        f = self.f
        reg = next((f.cc/'sessions').glob('*.json'))
        put(f.home/'waiting', {**json.loads(reg.read_text()), 'status': 'waiting'})
        mux = f.bin/'wzcli'
        put(mux, mux.read_text().replace(
            '#!/bin/bash\n', f'#!/bin/bash\n[[ $1 != send-text ]] || cp "$HOME/waiting" {reg}\n', 1))
        out, err = self.send('green', 'hello').communicate(timeout=15)
        self.assertIn('a dialog opened', err)
        self.assertEqual(self.enters(), 0)

    def test_no_receipt_for_other_enqueue_or_wrong_thread(self):
        f = self.f
        f.env.pop('WEZTERM_PANE')
        proc = self.send('--receipt', 'green', 'hello')
        self.await_enter()
        self.assertNotIn('[from', f.log())
        with (f.cc/'projects/test'/(f.claude+'.jsonl')).open('a') as stream:
            print(json.dumps(dict(type='queue-operation', operation='enqueue',
                                  content='other', sessionId=f.claude)), file=stream)
            print(json.dumps(dict(type='user', message=dict(content='hello'),
                                  sessionId=f.sid)), file=stream)
        out, err = proc.communicate(timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('no receipt', err)
        self.assertEqual(self.enters(), 1)

    def test_capped_claude_receipt_keeps_composer_empty(self):
        f = self.f
        now = int(time.time())
        put(f.cc/'accounts', 'personal ~/.claude - *\n')
        put(f.cc/'account-limits', 'personal * 5h 100\n')
        cache = f.cc/'cache/rate-limits'
        put(cache, f'{now}\t100\t{now+600}\t36\t{now+700}\t-\n')
        proc = self.send('--receipt', 'green', 'scheduled reminder')
        out, err = proc.communicate(timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('usage cap', err)
        self.assertFalse(f.log())
        put(cache, f'{now}\t100\t{now-1}\t36\t{now+700}\t-\n')
        self.test_claude_confirmed_prompt_and_busy_attachment()

    def test_refusal_before_paste(self):
        self.f.hook('PermissionRequest', tool_name='Bash')
        for flags in [(), ('--receipt',), ('--receipt', '--paste')]:
            proc = self.send(*flags, 'blue', 'secret')
            out, err = proc.communicate(timeout=5)
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn('secret', err + out)
            self.assertIn('refused', err)
        self.assertFalse(self.f.log())

    def waiter(self, state, seconds='4'):
        f = self.f
        return subprocess.Popen([REPO/'bin/wz', 'wait', 'blue', '--state', state,
                                 '--timeout', seconds], cwd=f.home, env=f.env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_wait_for_stop_and_idle(self):
        f = self.f
        self.assertEqual(f.cmd(REPO/'bin/wz', 'wait', 'blue', '--state', 'idle'),
                         'idle\n')
        finished = self.waiter('finished')
        time.sleep(.45)
        self.assertIsNone(finished.poll())
        f.hook('UserPromptSubmit', prompt='start')
        idle = self.waiter('idle')
        f.hook('PermissionRequest', tool_name='Bash')
        time.sleep(.45)
        for proc in [idle, finished]:
            self.assertIsNone(proc.poll())
        f.hook('Stop', last_assistant_message='done')
        for proc, state in [(idle, 'idle'), (finished, 'finished')]:
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(out, state+'\n')
        self.assertFalse(f.log())

    def test_wait_rejects_reused_pane(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='working')
        proc = self.waiter('idle')
        time.sleep(.5)
        f.hook('SessionEnd')
        f.add_claude(11, 'other')
        out, err = proc.communicate(timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(out)

    def test_wait_for_registration_before_first_turn(self):
        f = self.f
        f.hook('SessionEnd')
        proc = self.waiter('finished')
        time.sleep(.5)
        self.assertIsNone(proc.poll(), 'refused before registration')
        f.hook('SessionStart')
        f.hook('UserPromptSubmit', prompt='first turn')
        f.hook('Stop', last_assistant_message='ready')
        out, err = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(out, 'finished\n')

    def test_registration_grace_respects_timeout_and_ambiguity(self):
        f = self.f
        f.hook('SessionEnd')
        proc = self.waiter('finished', '1')
        out, err = proc.communicate(timeout=3)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('registration', err)
        f.hook('SessionStart')
        f.add_claude(13, 'blue')
        proc = self.waiter('finished', '20')
        out, err = proc.communicate(timeout=3)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('names 2 live sessions', err)

    def test_wait_timeout(self):
        proc = self.waiter('finished', '1')
        out, err = proc.communicate(timeout=4)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('timed out', err)

    def test_keys_go_as_arguments(self):
        # Never on stdin: a Windows probe in the WSL wrapper swallowed piped keys
        f = self.f
        subprocess.run([REPO/'bin/wz', 'key', 'blue', 'esc', 'enter'], env=f.env, cwd=f.home,
                       stdin=subprocess.DEVNULL, check=True, timeout=15)
        self.assertIn('--no-paste -- \x1b', f.log())
        self.assertEqual(self.enters(), 1)


if __name__ == '__main__':
    unittest.main()
