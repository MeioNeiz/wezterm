#!/bin/bash
# PreCompact: stdout becomes instructions for the compaction summary.
# Evidence: research/questions/handover-or-compact.md
cat <<'G'
Another turn of this same agent continues from your summary, so keep what cannot be re-derived from disk. Include, exact and brief:
- Jacob's requests, corrections and rulings in his own words, including what he ruled out, and what still waits on his yes. Never turn a pending question into an approval.
- Each decision with its reason, marked settled, and where the proof is (file, command, message). Do not reopen it.
- Approaches tried and dropped, with why.
- Standing rules given in this conversation.
- State: done and verified, done but unverified, not started; ids, figures, paths, branch, running jobs.
- Who said or owns what: Jacob, this agent, other sessions.
- The very next action.
Leave out tool output, file contents and anything a listed path already holds. Say plainly what you are unsure of.
G
