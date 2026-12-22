---
status: decided
priority: now
area: fleet
tags: [context]
description: When should a long-running Claude session compact, hand over or carry on?
decision: skills/fleet/SKILL.md#Handing work over
---
# When should a long-running Claude session compact, hand over or carry on?

Feeds: hooks/cc-context-nag.sh, hooks/cc-compact-guide.sh, auto-compact settings.

## Answer

Same task: carry on through auto-compact (C1, C2, C3). Different task, cold cache, account or
model change: fresh session (C4). Window 400k, compacting near 367k (C9). Our own test tied 250k with 400k
on quality (C7) and favoured 250k on modelled cost only (C8).

## Claims

- C1: A compacted session keeps more working knowledge than one started from a brief. for: [[compact-experiments#^f2]]
- C2: Repeated compaction does not measurably hurt a long rule-bound job on Opus 5.6. for: [[compact-experiments#^f4]], [[anthropic-harness-design#^f2]], [[amp-rebuilt#^f1]] against: [[compaction-continuity#^f1]]
- C3: Handing over for size mostly buys a re-read. for: [[compact-experiments#^f1]], [[anthropic-harness-design#^f3]]
- C4: A new task belongs in a fresh session. for: [[claude-session-management#^f2]]
- C5: Compacting too often costs more. for: [[compact-experiments#^f5]]
- C6: Summaries can drop a settled decision, so the summary is told to mark them. for: [[compaction-continuity#^f3]], [[compact-experiments#^f6]]
- C7: 250k and 400k give the same quality on a 440k-token audit. for: [[compact-experiments#^f8]]
- C8: 250k is the cheaper of the two for sessions that grow slowly. for: [[compact-experiments#^f9]]
- C9: 400k is a sound window: about 10% dearer than 320k, half the compactions. for: [[newstack-400k#^f1]], [[claude-code-model-config#^f1]]
- C10: Finished related work left in context hurts, so split at task boundaries. for: [[boolean-context-rot#^f1]]
- C11: When a session hands itself over, it should write the note. for: [[compact-experiments#^f10]]
- C12: Idle compaction is not worth it here: off, hand a cold session over only when its work resumes. for: [[compact-experiments#^f12]]

## Disagreements

Cost: our model says 26% more per call at 400k than 250k; Fin measured about 10% for 320K to 500K. Trust theirs.

The continuity paper found summaries lose direction, on one case with a 27B local model. Our runs did not
test a mid-design change of direction. A natural case from our own sessions would settle it.

## Open

- Real use: compactions per session, redone work, Jacob correcting a forgotten ruling. Recheck early January.
- 250k against 400k: tied on an audit (C7); not tested on work where early detail matters late.
