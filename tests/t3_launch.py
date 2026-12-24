"""Starting a T3 thread and changing what it runs on. python3 -B tests/t3_launch.py"""
import json
import unittest

from t3_server import Case, enter, wait_until

from t3_client import INTERACTION, RUNTIME, new_id


class Launch(Case):
    def setUp(self):
        self.c = self.server.client
        self.models = self.c.models()
        self.pick = next(m for m in self.models if m['driver'] == 'claudeAgent')

    def test_the_models_on_offer(self):
        self.assertTrue(all(m['model'] and m['name'] and m['instance'] for m in self.models))
        efforts = [o for m in self.models for o in m['options'] if o['id'] == 'effort']
        self.assertTrue(efforts and all('high' in o['values'] for o in efforts), self.models[:2])

    def test_an_empty_thread_then_its_first_turn(self):
        chosen = self.c.selection(self.pick['instance'], self.pick['model'], effort='high')
        cid = new_id('cc-t3-ui:')
        tid = self.c.launch(self.server.project, 'Fresh', chosen, cid, interaction='plan')
        self.assertEqual(self.c.launch(self.server.project, 'Fresh', chosen, cid,
                                       interaction='plan'), tid, 'a repeat made a second one')
        t = self.server.watch(tid)
        self.assertEqual((t.runs, t.sid()), ({}, None))
        self.assertEqual((t.thread['modelSelection'], t.thread['interactionMode']),
                         (chosen, 'plan'))
        self.c.command('message.dispatch', threadId=tid, messageId=new_id(), text='hello',
                       attachments=[], dispatchMode={'type': 'queue_after_active'},
                       createdBy='user', creationSource='web')
        self.assertTrue(wait_until(lambda: t.runs and t.sid() and not t.active()))
        rows = map(json.loads, (self.server.home/'fake-claude.log').read_text().splitlines())
        started = next(r['start'] for r in rows if r['sid'] == t.sid() and 'start' in r)
        self.assertIn('--effort', ' '.join(started))

    def test_with_a_first_message_and_then_changed(self):
        chosen = self.c.selection(self.pick['instance'], self.pick['model'])
        tid = self.c.launch(self.server.project, 'Told', chosen, new_id('cc-t3-ui:'), 'hello')
        t = self.server.watch(tid)
        self.assertTrue(wait_until(lambda: len(t.runs) == 1 and not t.active()))
        other = next(m for m in self.models if m['driver'] == 'claudeAgent'
                     and m['model'] != self.pick['model'])
        self.c.set_model(tid, self.c.selection(other['instance'], other['model']))
        self.assertTrue(wait_until(
            lambda: t.thread['modelSelection']['model'] == other['model']))
        for mode in RUNTIME:
            self.c.set_runtime(tid, mode)
            self.assertTrue(wait_until(lambda: t.thread['runtimeMode'] == mode), mode)
        for mode in reversed(INTERACTION):
            self.c.set_interaction(tid, mode)
            self.assertTrue(wait_until(lambda: t.thread['interactionMode'] == mode), mode)


if __name__ == '__main__':
    enter()
    unittest.main()
