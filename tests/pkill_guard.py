"""hooks/cc-pkill-guard.sh: which commands it denies, and that setup.sh registers it on macOS
only. Runs none of them, nor setup.sh. python3 -B tests/pkill_guard.py"""
import json
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO/'hooks/cc-pkill-guard.sh'
DENY = [
    'cd x; pkill -f "next dev -H 127.0.0.1 -p 3107"; pkill -f "next-server" -n 2>/dev/null; ls',
    'pkill -f next dev',
    'pkill node -9',
    'pkill -f foo 2>/dev/null -n',
    'pkill -HUP foo -n',
    'sudo pkill -u me foo -x',
    "sh -c 'pkill -f foo -n'",
    'kill $(pgrep -f foo -n)',
    'pkill -f -- foo -n',
    'if true; then\n  pkill -f foo \\\n -n\nfi',
]
ALLOW = [
    'pkill -n -f "next-server" 2>/dev/null || true',
    'pkill -f "next dev -H 127.0.0.1 -p 3107"; rm -r x',
    'pkill -9 -f foo && echo -n done',
    'pkill -HUP foo',
    'pkill -u me -P 12 foo',
    'pkill --signal TERM foo',
    'pkill -f -- -n',
    'pkill -F run.pid',
    'pkill -f foo # -n later',
    'pkill -f foo >/dev/null 2>&1 &\necho -n x',
    'pgrep -f foo -l',
    'kill $(pgrep -n -f foo)',
    'grep -rn pkill bin hooks',
    'killall Dock',
    'ls -n',
]


class PkillGuard(unittest.TestCase):
    def denied(self, cmd):
        event = json.dumps({'tool_name': 'Bash', 'tool_input': {'command': cmd}})
        r = subprocess.run([HOOK], input=event, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ''), cmd)
        return '"deny"' in r.stdout

    def test_commands(self):
        for cmd in DENY + ALLOW:
            with self.subTest(cmd):
                self.assertEqual(self.denied(cmd), cmd in DENY)

    def registered(self, system, settings):
        """setup.sh's own jq program, on these settings"""
        program = (REPO/'setup.sh').read_text().split('--arg os "$(uname)" \'\n')[1]
        program = program.split('\n\' "$settings" >"$tmp"')[0]
        return json.loads(subprocess.run(
            ['jq', '--arg', 'home', '/h', '--arg', 'os', system, program], check=True,
            input=json.dumps(settings), capture_output=True, text=True).stdout)

    def test_registered_on_macos_only(self):
        linux, mac = (self.registered(x, {}) for x in ('Linux', 'Darwin'))
        self.assertNotIn('pkill', json.dumps(linux))
        added = [x for x in mac['hooks']['PreToolUse'] if x not in linux['hooks']['PreToolUse']]
        self.assertEqual([x['matcher'] for x in added], ['Bash'])
        self.assertIn('cc-pkill-guard.sh', added[0]['hooks'][0]['command'])
        for system, had in (('Linux', linux), ('Darwin', mac)):
            self.assertEqual(self.registered(system, had), had)


if __name__ == '__main__':
    unittest.main()
