"""The cold rule, in bash (cc-account --lib) and in Python (t3_safety), on the same records.
python3 -B tests/cold.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO/'fleet'))
import t3_safety  # noqa: E402

SID = '11111111-1111-4111-8111-111111111111'
NOW = int(time.time())
HOUR = 3600


class Cold(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for d in ('.claude/cache/context', '.claude/bin'):
            (self.home/d).mkdir(parents=True)
        (self.home/'.claude/bin/cc-account').symlink_to(REPO/'bin/cc-account')

    def record(self, expires):
        path = self.home/'.claude/cache/context'/SID
        path.unlink(missing_ok=True)
        if expires is not None:
            path.write_text(f'40\t1000000\t{NOW}\t{expires}\t-\t-\n')

    def bash(self, function, *args):
        r = subprocess.run(['/bin/bash', '-uc', f'source "{REPO}/bin/cc-account" --lib\n'
                            f'{function} "$@"\necho "$CACHE_UNTIL"', '-', *map(str, args)],
                           env={'HOME': str(self.home), 'PATH': '/usr/bin:/bin'},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ''))
        return int(r.stdout.strip() or 0)

    def test_a_terminal_session(self):
        ago = (NOW - 100) * 1000
        for expires, seen, want in ((NOW + 5, ago, NOW + 5), (NOW - 5, ago, NOW - 5),
                                    ('-', ago, NOW - 100 + HOUR), (None, ago, NOW - 100 + HOUR),
                                    (None, 0, 0), (None, '', 0), ('-', '-', 0)):
            self.record(expires)
            self.assertEqual(self.bash('cache_until', SID, seen), want, (expires, seen))
        self.assertEqual(self.bash('cache_until', '', ago), NOW - 100 + HOUR)

    def test_a_t3_thread_is_the_same_in_both_languages(self):
        for expires in (None, '-', NOW + 5, NOW - 2 * HOUR):
            for ran in ('', NOW - 100, NOW - 3 * HOUR):
                self.record(expires)
                until = t3_safety.warm_until(SID, ran, self.home)
                self.assertEqual(self.bash('cache_until_t3', SID, ran), until, (expires, ran))
                known = [x for x in (expires, ran and ran + HOUR) if isinstance(x, int)]
                self.assertEqual(until, max(known, default=0))

    def test_the_hook_refuses_a_cold_one(self):
        hook = self.home/'cc-hold.sh'
        hook.symlink_to(REPO/'hooks/cc-hold.sh')
        roster = self.home/'.claude/bin/cc-roster'
        (self.home/'.claude/sessions').mkdir()

        def send(status, seen):
            (self.home/'.claude/sessions/1.json').write_text(json.dumps(dict(
                sessionId=SID, pid=os.getpid(), name='anna', status=status,
                statusUpdatedAt=seen * 1000)))
            roster.write_text(f"#!/bin/bash\nprintf '{SID}\\tanna\\t{status}\\t-\\t1\\t/x\\t1\\t"
                              f"{seen * 1000}\\t1\\n'\n")
            roster.chmod(0o755)
            r = subprocess.run(
                [hook, 'tool'], input='{"tool_name":"SendMessage","tool_input":{"to":"anna"}}',
                env={'HOME': str(self.home), 'PATH': os.environ['PATH']}, capture_output=True, text=True)
            self.assertIn((r.returncode, bool(r.stderr)), ((0, False), (2, True)), r.stderr)
            return r.returncode == 2
        self.record(None)
        self.assertFalse(send('idle', NOW - 100))
        self.assertTrue(send('idle', NOW - 2 * HOUR))
        self.assertTrue(send('errored', NOW - 2 * HOUR))
        self.assertFalse(send('busy', NOW - 2 * HOUR))
        self.assertFalse(send('idle', 0))
        self.record(NOW - 5)
        self.assertTrue(send('idle', NOW - 100))
        # Neither does it open nor shut without the library's link
        (self.home/'.claude/bin/cc-account').unlink()
        self.assertTrue(send('idle', NOW - 100))
        self.record(None)
        self.assertFalse(send('idle', NOW - 100))


if __name__ == '__main__':
    unittest.main()
