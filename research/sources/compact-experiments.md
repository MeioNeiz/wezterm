---
title: Handover against compaction, local runs
url: file:research/raw/compact-experiments.md
kind: dataset
for: [handover-or-compact]
looked: 2026-12-22
depth: ran
relevance: high
grade: B/fair
description: Replays of nine real handovers, a long audit under repeated compaction, and an output cap test
---
# Handover against compaction, local runs

Replays on unsaved forks, plus 21 days of transcripts.

## Assessment

- Evidence: B. Real sessions, small samples, one model.
- Reasoning: fair. Blind grading by the same model; questions written from the full context.
- Interests: ours.
- Weigh: recall gap is large and consistent. Cost, guided-summary and cap differences are small.

## Findings

- [context] Half of handed-over sessions were back at 150k in 15 minutes. ^f1
  > "232 of 480 reached 150k within 15 minutes"
- [context] A compacted session remembers more than one started from a brief. ^f2
  > "from memory: full context 10.0, compacted 7.94, handover brief 4.94"
- [context] Both recover nearly everything by looking it up. ^f3
  > "after Read/Grep/Glob: compacted 9.72, handover brief 9.89"
- [context] Three compactions did not hurt a long audit or its standing rules. ^f4
  > "found 14, 13, 14 of 15; no rule breaks in either"
- [context] Compacting very often costs money and time. ^f5
  > "cost 1.90 to 2.03 dollars against 2.12 to 2.21"
- [context] Guided summaries helped slightly. ^f6
  > "plain 8.44, guided 8.78"
- [context] Capping Bash output at 10k made no useful difference. ^f7
  > "score 8.17 against 8.33, context 37k against 40k"
- [context] 250k and 400k windows tied on quality, every run at the ceiling. ^f8
  > "window 400k: compacted once, at 366k to 367k; found 33 and 33 of 33"
- [context] (inferred) Modelled on our sessions' growth, 400k costs more per call than 250k. ^f9
- [context] A note by the outgoing session beats a brief of its last replies. ^f10
  > "from memory: own note 8.61, brief of last replies 5.00, compacted 8.11"
- [context] The window size is read at session start, the on switch is live. ^f11
  > "a changed autoCompactWindow did not, it is read at start"
- [context] Idle sessions are rarely returned to, so a cold handover on demand beats idle compaction. ^f12
  > "209 cases, 39 returned to (19%)"
