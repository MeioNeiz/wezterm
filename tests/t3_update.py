#!/usr/bin/env python3
"""A window that moves to a new version of its own code. On a copy, against an isolated T3"""
import os
import shutil
import time
import unittest

from t3_server import REPO, Case, enter, wait_until


def settled(t):
    return wait_until(lambda: t.runs and not t.active(), 15)


class Updating(Case):
    def setUp(self):
        self.code = self.server.root/'code'
        shutil.rmtree(self.code, ignore_errors=True)
        for d in ('bin', 'fleet'):
            shutil.copytree(REPO/d, self.code/d, ignore=shutil.ignore_patterns('__pycache__'))
        self.change('t3_update.py', 'LOOK, SETTLED = 2, 5', 'LOOK, SETTLED = .3, 1')
        self.change('t3_update.py', 'QUIET, QUIET_DRAFT = 5, 25', 'QUIET, QUIET_DRAFT = 1, 3')
        self.change('t3_update.py', 'random.uniform(0, 4)', '0')
        self.starts = self.code/'starts'
        self.change('t3_update.py', '    def setup_update(self):\n',
                    "    def setup_update(self):\n        '--check' in sys.argv or "
                    f"open({str(self.starts)!r}, 'a').write('x')\n")

    def change(self, name, old, new):
        path = self.code/'fleet'/name
        text = path.read_text()
        self.assertEqual(text.count(old), 1, old)
        path.write_text(text.replace(old, new))

    def open(self, title):
        t = self.server.start('hello', title)
        assert settled(t)
        u = self.ui(size=(30, 110), command=['bash', str(self.code/'bin/cc-t3-ui'), t.id])
        u.until('Echo: hello')
        return t, u

    def test_a_new_version_in_place(self):
        t, u = self.open('In place')
        self.change('t3_ui.py', "'enter sends'", "'enter SENDS'")
        u.until('enter SENDS', 25)
        u.until('Echo: hello')
        self.assertEqual(os.waitpid(u.pid, os.WNOHANG), (0, 0))
        u.send('still works\r')
        u.until('Echo: still works', 20)
        # A draft waits longer and comes along
        u.send('half a thought')
        self.change('t3_ui.py', "'enter SENDS'", "'enter really sends'")
        u.until('Now on the newest version', 25)
        u.until('❯ half a thought')
        u.send('\x03')
        u.until('enter really sends')
        self.assertEqual(len(t.runs), 2)
        time.sleep(6)
        u.pump()
        self.assertEqual(self.starts.read_text(), 'xxx', 'once each, and not again and again')
        self.assertEqual(u.screen.unknown, [])
        u.send('\x04')
        u.until('Detached. The thread stays in T3')
        self.assertEqual(u.close(), 0)

    def test_not_while_it_is_used_and_not_to_a_broken_one(self):
        t, u = self.open('In use')
        u.send('/help\r')
        u.until('Stopping and leaving')
        self.change('t3_ui.py', "'enter sends'", "'enter SENDS'")
        time.sleep(5)
        u.pump()
        self.assertIn('Stopping and leaving', u.screen.text())
        u.send('\x1b')
        u.until('enter SENDS', 25)
        path = self.code/'fleet/t3_ui.py'
        good = path.read_text()
        path.write_text(good + '\nthis is no python\n')
        time.sleep(4)
        u.send('/restart\r')
        u.until('Not restarted, the new version does not start', 20)
        path.write_text(good.replace("'enter SENDS'", "'enter sends again'"))
        time.sleep(.2)
        u.send('/restart\r')
        u.until('enter sends again', 25)


if __name__ == '__main__':
    enter()
    unittest.main()
