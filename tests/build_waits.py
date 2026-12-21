"""Linux queue view with disposable shells, fleet map and ledger."""
import os
import signal
import subprocess as sp
import time
import unittest

import fleet
from fleet import put


class Builds(unittest.TestCase):
    def setUp(self):
        f = self.f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.home = h = f.home
        self.check = h/'tools/check.sh'
        # The gate inherits this shell's descriptors. Neither script uses a live gate.
        put(self.check, '''#!/bin/bash
# MEIOSIM_LOCK WOW_GATE
case $1 in
    build) bash "$HOME/wow-gate" "$0" ;;
    --gated)
        exec 10<>"$HOME/token"
        exec 11<>"$HOME/token.2"
        flock 10
        flock 11
        touch "$HOME/ready"
        sleep 12 ;;
    test)
        exec 10<>"$HOME/token"
        flock 10
        sleep 12 | tee "$HOME/log" ;;
    short) sleep 0.7 ;;
    gate) bash "$HOME/wow-gate" ;;
    *) sleep 12 ;;
esac
''')
        put(h/'wow-gate', '''#!/bin/bash
if [[ $1 ]]; then bash "$1" --gated install; else sleep 12; fi
''')
        self.ledger = h/'docs/notes/.fleet-coordinator.json'
        put(self.ledger, dict(root=str(h), tasks={
            'input': dict(sid=f.sid, state='blocked'),
            'audit': dict(sid=f.claude, state='progress'),
        }, steps={'review': dict(state='ready'), 'closed': dict(state='done')}))
        self.before = self.ledger.read_bytes()
        self.pid = next((f.cc/'sessions').glob('*.json')).stem
        f.env['MEIOSIM_LOCK'] = str(h/'token')

    def job(self, arg, **env):
        p = sp.Popen(['bash', self.check, arg], cwd=self.home, start_new_session=True,
                     env={**self.f.env, 'CODEX_THREAD_ID': self.f.sid, **env})

        def cleanup():
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()

        self.addCleanup(cleanup)
        return p

    def report(self, *args):
        out = self.f.cmd('cc-codex', 'coord', 'builds', *args)
        self.assertEqual(self.before, self.ledger.read_bytes())
        self.assertFalse(self.f.log())
        return out

    def test_idle_busy_and_chain(self):
        f = self.f
        f.hook('UserPromptSubmit', prompt='working')
        self.job('wait')
        self.job('build', WEZTERM_PANE='12', CLAUDE_PID=self.pid, CODEX_THREAD_ID='')
        for _ in range(100):
            if (self.home/'ready').exists():
                break
            time.sleep(.01)
        put(f.cc/'fleet/hold'/f.claude, 'held')
        out = self.report()
        self.assertIn('Visible checks 2, waiting 2', out)
        self.assertIn('test wait token | blue p11 busy input[blocked]', out)
        self.assertIn('build wait memory | green p12 idle held audit[progress]', out)
        self.assertIn('leader work | review', out)
        self.assertNotIn('closed', out)
        put(f.cc/'wezterm-sessions/12', f.sid)
        self.assertNotIn('audit[', self.report())

    def test_stale_identity_and_gate(self):
        self.job('test', CODEX_THREAD_ID=self.f.claude)
        self.job('gate', CODEX_THREAD_ID='')
        self.job('wait', MEIOSIM_LOCK=str(self.home/'elsewhere'))
        self.job('status')
        out = self.report()
        self.assertIn('Visible checks 2, waiting 1, building 1', out)
        self.assertIn('building | unresolved', out)
        self.assertIn('wait gate | unresolved', out)

    def test_exit_and_timeout(self):
        self.job('wait')
        self.assertIn('Timeout', self.report('--wait', '1'))
        p = self.job('short')
        self.assertIn(f'Check {p.pid} exited', self.report('--wait', '4'))
        p.wait()


if __name__ == '__main__':
    unittest.main(verbosity=2)
