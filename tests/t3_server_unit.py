"""Exercise fixture failures without launching T3 or signalling any process."""
import os
import signal
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import t3_server as fixture


class Both(fixture.Server):
    codex = True


class Cleanup(unittest.TestCase):
    def setUp(self):
        def replace(target, **kw):
            change = patch(target, **kw)
            self.addCleanup(change.stop)
            return change.start()

        env = patch.dict(os.environ, T3_TEST_BINARY='/fake/t3', T3_TEST_CODEX='/fake/codex')
        env.start()
        self.addCleanup(env.stop)
        replace('subprocess.run')
        self.model = Mock()
        self.server = Mock(pid=123, poll=Mock(return_value=None))
        self.spawn = replace('subprocess.Popen', side_effect=[self.model, self.server])
        self.kill = replace('os.killpg')
        self.client = replace('t3_server.Client').return_value
        self.ready = replace('t3_server.wait_until', return_value=True)

    def check_closed(self):
        self.kill.assert_called_once_with(123, signal.SIGTERM)
        self.server.wait.assert_called_once()
        self.model.kill.assert_called_once()
        self.model.wait.assert_called_once()

    def test_startup_timeout(self):
        self.ready.return_value = False
        with self.assertRaises(AssertionError):
            Both()
        self.check_closed()

    def test_client_failure(self):
        self.client.start.side_effect = RuntimeError('connect')
        with self.assertRaisesRegex(RuntimeError, 'connect'):
            Both()
        self.client.close.assert_called_once()
        self.check_closed()

    def test_server_exec_failure(self):
        self.spawn.side_effect = [self.model, OSError('exec failed')]
        with self.assertRaisesRegex(OSError, 'exec failed'):
            Both()
        self.kill.assert_not_called()
        self.model.kill.assert_called_once()
        self.model.wait.assert_called_once()
        self.assertTrue(self.spawn.call_args.kwargs['stdout'].closed)

    def test_close_continues_after_client_error(self):
        def connect(base, on_event):
            self.client.subscribe.side_effect = lambda *args: on_event('shell', {
                'kind': 'snapshot', 'snapshot': {'projects': [{'id': 'test'}]}})
            return self.client

        fixture.Client.side_effect = connect
        server = Both()
        self.client.close.side_effect = RuntimeError('disconnect')
        with self.assertRaisesRegex(RuntimeError, 'disconnect'):
            server.close()
        server.close()
        self.check_closed()
        self.assertFalse(server.root.exists())

    def test_parent_death(self):
        self.client.start.side_effect = RuntimeError('connect')
        with self.assertRaisesRegex(RuntimeError, 'connect'):
            Both()
        with patch.object(fixture, 'LIBC') as libc:
            libc.prctl.return_value = 0
            signals = [signal.SIGKILL, signal.SIGTERM]
            for call, sig in zip(self.spawn.call_args_list, signals, strict=True):
                guard = call.kwargs['preexec_fn']
                with patch('os.getppid', return_value=os.getpid()):
                    guard()
                libc.prctl.assert_called_once_with(1, sig, 0, 0, 0)
                libc.prctl.reset_mock()
                with patch('os.getppid', return_value=-1), self.assertRaises(OSError):
                    guard()
                libc.prctl.reset_mock()
                libc.prctl.return_value = -1
                with patch('os.getppid', return_value=os.getpid()), self.assertRaises(OSError):
                    guard()
                libc.prctl.reset_mock()
                libc.prctl.return_value = 0


class Runner(unittest.TestCase):
    def test_both_runners_close_on_begin_failure(self):
        import t3_agents
        import t3_coord

        for module, suite in [(t3_agents, t3_agents.Agents), (t3_coord, t3_coord.Coord)]:
            with self.subTest(module=module.__name__), \
                    patch.object(t3_agents.Agents, 'server', create=True), \
                    patch.object(module, 'Both') as both, \
                    patch.object(suite, 'begin', side_effect=RuntimeError('setup')), \
                    self.assertRaisesRegex(RuntimeError, 'setup'):
                module.main()
            both.return_value.close.assert_called_once()


class Lifetime(unittest.TestCase):
    def command(self):
        with patch.dict(os.environ, {fixture.INSIDE: ''}), \
                patch.object(Path, 'glob', return_value=[]), \
                patch('shutil.which', return_value='/fake/t3'), \
                patch('os.execvpe') as execute:
            fixture.enter()
        return execute.call_args.args

    def test_detached_watchers_and_model_share_the_test_pid_namespace(self):
        program, args, env = self.command()
        self.assertEqual(program, 'unshare')
        self.assertIn('-rn', args)
        self.assertIn('--pid', args)
        self.assertIn('--kill-child', args)
        self.assertIn('--mount-proc', args)
        self.assertEqual(env[fixture.INSIDE], '1')
        self.assertEqual(args[-len(sys.argv):], sys.argv)

    def test_init_reaps_orphans_and_returns_the_test_status(self):
        _, args, _ = self.command()
        self.assertIn(fixture.INIT, args)
        init = fixture.INIT
        with patch('os.fork', return_value=7), \
                patch('os.wait', side_effect=[(8, 0), (7, 3 << 8)]) as wait, \
                self.assertRaises(SystemExit) as result:
            exec(init, {})
        self.assertEqual(result.exception.code, 3)
        self.assertEqual(wait.call_count, 2)


if __name__ == '__main__':
    unittest.main()
