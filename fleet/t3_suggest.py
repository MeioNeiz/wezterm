"""What may be said next, grey in the empty box, as Claude Code has it. A part of t3_ui.App.

T3 has the agent write it after a turn, whether a window asks or not, and never takes it back:
it still offers the last one while the next turn runs, and after going back over it."""
from t3_bang import is_shell
from t3_view import clean

GONE = 'cancelled', 'rolled_back'


class Suggest:
    def setup_suggest(self):
        self.guess = None  # T3's: of which turn, and the words

    @staticmethod
    def guesses(thread):
        return 'guess ' + thread.id

    def listen(self):
        if not self.subagent():
            self.client.subscribe(self.guesses(self.thread), 'orchestration.'
                                  'subscribePromptSuggestion', {'threadId': self.thread.id})

    def suggested(self):
        """The words, while they fit what was said last and nothing is written yet. Not beside a
        question, which may outlive its turn: tab goes to that"""
        t, guess = self.thread, self.guess
        if not guess or not t or not t.loaded or t.ended or self.editor.text or self.recipient or \
                self.starting or self.sending or self.going or self.subagent() or \
                self.archived() or self.ask():
            return ''
        last = max((r for r in t.runs.values() if r['status'] not in GONE),
                   key=lambda r: r['ordinal'], default={})
        if last.get('id') != guess.get('runId') or last['status'] != 'completed' or self.coming():
            return ''
        return ' '.join(clean(guess.get('text')).split())

    def take_guess(self):
        """Into the box, to be changed or sent like typed words"""
        words = self.suggested()
        if words:
            # The agent's words: never a command to run here
            self.editor.take('paste', ' ' * is_shell(words) + words, self.key)
        return bool(words)
