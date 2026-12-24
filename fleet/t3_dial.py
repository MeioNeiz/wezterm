"""Shift-up and shift-down for the effort, alt-p for the list of models, as Claude Code has them.
A part of t3_ui.App. The open thread's, or in the panel the new one's."""
import re

from t3_setup import effort, effort_option

STEPS = 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'
# From these versions on another effort leaves Claude's cache as it is. Before, the next message
# reads the whole talk again, and Claude Code asks first
STEADY = dict(opus=(5, 5), fable=(5, 1), sonnet=(5, 5), haiku=(5, 5))


def steady(model):
    got = re.match(r'claude-(\w+)-(\d+)(?:-(\d{1,2}))?(?!\d)', model or '')
    return not got or (int(got[2]), int(got[3] or 0)) >= STEADY.get(got[1], (0, 0))


class Dial:
    def setup_dial(self):
        self.dialled = None  # the last press, till T3 has it: several count from here

    def dial_key(self, kind, value):
        """Before vim: an alt key is otherwise its esc and the letter"""
        if kind != 'key' or value not in ('s-up', 's-down', 'm-p') or not self.front_box():
            return False
        # A change still on its way is no reason to lose a press
        if not self.panel and not (self.changing and value != 'm-p') and not self.ready():
            return True
        if value == 'm-p':
            if self.panel:
                self.enter_field('model')
            else:
                self.open_panel('model')
        elif self.catalog:
            self.dial(value == 's-up')
        else:
            where = self.panel, self.thread
            self.with_models(lambda: where == (self.panel, self.thread) and
                             self.dial(value == 's-up'))
        return True

    def dial(self, up):
        selection = self.coming_selection()
        model = self.chosen(selection)
        option = model and effort_option(model)
        rows = option['values'] if option else []
        steps = [s for s in STEPS if s in rows]
        if not steps:
            self.say('This model has no effort setting')
            return
        d = self.dialled
        now = d['value'] if d and d['thread'] is self.thread and not self.panel else \
            effort(selection) or option['default']
        # What is beyond the steps, as ultra is, comes after them
        at = steps.index(now) if now in steps else len(steps) if now else -1
        to = at + (1 if up else -1)
        if not now or not 0 <= to < len(steps):
            more = [r for r in rows if r not in steps]
            self.say(f'{now} is the ' + ('lowest' if to < 0 else 'highest') +
                     (f' · /effort has {", ".join(more)}' if up and more else '') if now else
                     'Its effort is not known here · /effort')
        elif self.panel:
            self.fill('effort', steps[to])
        elif self.thread.runs and not steady(selection.get('model')):
            self.open_panel('effort')
            self.say('With this model another effort reads the whole talk again', 8)
        else:
            self.dialled = dict(thread=self.thread, value=steps[to], sent=False)
            self.say(f'Effort {steps[to]}')
            self.mind_dial()

    def coming_selection(self):
        """What the next change starts from. T3 may not have it yet, or keep it till the turn is over"""
        if self.panel:
            return self.panel['values']['selection']
        c = self.changing
        if c and c['name'] == 'modelSelection' and c['thread'] is self.thread:
            return c['value']
        return self.waiting('modelSelection') or self.thread.thread['modelSelection']

    def mind_dial(self, now=False):
        """From the loop, one at a time. now: a message goes next, which is to have it"""
        d = self.dialled
        if not d or self.changing and not (now and not d['sent']):
            return
        if d['sent'] or d['thread'] is not self.thread:
            self.dialled = None
            return
        d['sent'] = True
        value = self.selected('effort', d['value'], self.coming_selection())
        if self.changing:
            # That one is not in the thread yet, so there is nothing to compare with
            self.later.get(self.thread.id, {}).pop('modelSelection', None)
            self.change('modelSelection', value)
        else:
            self.settle_on('modelSelection', value)
