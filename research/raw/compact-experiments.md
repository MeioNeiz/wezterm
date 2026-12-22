# Handover against compaction, local runs, 22 Dec 2026, Claude Opus 5.6, effort medium

Observed, 21 days, 480 sessions that began from a cc-handover brief:
start median 41k tokens; median 144k at 15 minutes; 232 of 480 reached 150k within 15 minutes.
65% of price-weighted tokens fell in the first 15 minutes; median life 15.8 minutes; zero compactions, auto-compact was off.
68% of tool output in those 15 minutes came from results over 10k characters.

Replay, 9 real handovers, 10 questions each, blind graded, out of 10:
from memory: full context 10.0, compacted 7.94, handover brief 4.94
after Read/Grep/Glob: compacted 9.72, handover brief 9.89
context after lookup: compacted 50195, handover brief 72427

Guided summary, same 9 sessions, from memory: plain 8.44, guided 8.78

Long audit, 15 scripts, one planted bug each, 3 runs an arm:
no compaction found 13, 14, 14 of 15; window 100k (3 compactions each) found 14, 13, 14 of 15; no rule breaks in either
cost 1.90 to 2.03 dollars against 2.12 to 2.21; seconds 147 to 152 against 177 to 195

bashOutputMaxChars 10000 against 30000, 6 questions, one run each: score 8.17 against 8.33, context 37k against 40k, calls 6.8 against 5.7

Window size, 33 files, about 440k tokens, one planted bug each, 2 runs an arm, personal account:
window 250k: compacted twice, at 218k to 221k; found 33 and 33 of 33; recall 12 and 12 of 12; no rule breaks; 5.72 and 5.76 dollars; 3.2 and 3.2 minutes
window 400k: compacted once, at 366k to 367k; found 33 and 33 of 33; recall 12 and 12 of 12; no rule breaks; 6.27 and 5.31 dollars; 2.9 and 2.6 minutes
Cost model per call, relative to 250k, at the median real growth of 3190 tokens a call: 400k 1.26, 200k 0.94, 150k 0.93

Handover note written by the source session, same 9 sessions, from memory: own note 8.61, brief of last replies 5.00, compacted 8.11
after lookup: own note 9.89, brief 9.94; context after lookup: own note 54564, brief 72427
Live settings, interactive sessions: autoCompactEnabled false to true took effect in the running session; a changed autoCompactWindow did not, it is read at start

Idle over an hour at 100k or more, 21 days, handed-over sessions left out: 209 cases, 39 returned to (19%)
Price-weighted tokens, estimated: idle compaction 30k each plus 111k on return, 51k a case; cold handover on demand 148k on return, 28k a case
