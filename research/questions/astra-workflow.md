---
status: answered
priority: soon
area: astra
tags: [effort, context, prompts, evaluation]
description: How should we run GPT-6.3 Astra for interactive work and coordination?
---
# How should we run GPT-6.3 Astra for interactive work and coordination?

Feeds: docs/codex.md and coordinator handover policy

## Answer

Keep high for the lead and difficult debugging. Trial medium on repeatable checks.
Reserve xhigh and max for cases where an independent check exposes a gap in high.
Give each pane a bounded outcome, owned paths and a check another worker can repeat.
Parallelise investigation, with one writer per shared file (C1, C2, C3, C4, C5).

All 167 token-count observations in four tooling threads used a 258,400-token
denominator. A 1,050,000-token API window describes a different surface. Keep the
local checkpoints as safety margins. Native compaction and transferring a role
have separate triggers. None of the four histories establishes a quality cliff or
a measured benefit from transferring early (C6, C7, C8, C9, C10, C11).
Later replay found two natural compactions in the continuing coordinator.
Both retained the 258,400 denominator (C15). Keep the matched quality trial separate.

## Claims

- C1: High is recommended for difficult planning. for: [[astra-reason#^f1]]
- C2: Extra high needs an evaluated benefit. for: [[astra-reason#^f2]]
- C3: Max is aimed at the hardest tasks. for: [[astra-reason#^f3]]
- C4: Coding briefs should specify tools and tests. for: [[astra-prompt#^f1]]
- C5: Concurrent edits carry coordination costs. for: [[astra-workers#^f1]], [[astra-workers#^f2]]
- C6: Astra's API advertises 1.05M tokens. for: [[astra-model#^f1]]
- C7: All four WSL threads used 258,400. for: [[local-astra#^f1]], [[local-astra#^f2]], [[local-astra#^f3]], [[local-astra#^f4]], [[local-astra#^f5]]
- C8: The local thresholds are provisional and capped. for: [[astra-policy#^f1]], [[astra-policy#^f2]], [[astra-policy#^f3]]
- C9: Coordination checkpoints precede worker checkpoints. for: [[local-astra#^f6]], [[local-astra#^f7]]
- C10: The CLI has a separate auto-compaction setting. for: [[astra-cli#^f1]]
- C11: Compaction aims to retain working state. for: [[astra-compact#^f1]]
- C12: Hold the job fixed while varying history size. for: [[astra-loca#^f1]], [[astra-loca#^f2]]
- C13: Evaluate prompt edits on matching tasks. for: [[astra-astra#^f1]], [[astra-astra#^f2]]
- C14 (inferred): Compare budgets on the same task before changing defaults. from: C7, C8, C12, C13
- C15: Both observed coordinator compactions retained the same effective window. for: [[local-astra#^f8]]

## Disagreements

The model card reports capacity, the local catalogue reports a configured
window of 272,000 and a usable fraction of 95%, and actual turns report 258,400.
They answer different questions. The local event wins for the live display.
The independent paper motivates the method only. It cannot select a percentage
for Astra. The worker guide describes native agents, so using the same ownership
principles for WezTerm is a local inference.

## Options

| Option | Claims for | Claims against | Would change if |
| --- | --- | --- | --- |
| High by default | C1 | No matched local comparison | Medium passes repeated checks faster |
| Max everywhere | C3 for difficult tasks | C2, C13 | Paired trials reduce costly misses |
| Earlier lead checkpoints | C8, C9 | Extra work per transfer | Clean recovery at later thresholds |

## Open

- Does high beat medium at detecting a stale ownership claim?
- Does max catch missed edge cases when high already gets a second review?
- Can natural compaction preserve open assignments as reliably as a fresh brief?
- What wall time and tokens are spent re-reading prior state after each strategy?
- How much headroom do a real build, a retry and its verification need together?

## Reproducible evaluation

Freeze the fixture checkout and compare the same model, tool permissions, outputs
and grading rules. First vary only effort. Then fix effort and vary meaningful
history at 25%, 50% and 70% of the observed window. Keep evidence position balanced.
Use disposable projects and simulated panes. No live transfers or production edits.

1. Picker task. Mix active, stopped, duplicate and unregistered records. Require
   exact count, correct target and zero messages to stale panes.
2. Coordinator task. Plant a hold, a failed worker and a missing output. Require
   one leader, no duplicate assignments, recovery of the hold and rejection of
   the missing result.
3. Handover task. Give the same outstanding decisions and changed files to
   continued context, compacted context and a fresh brief. Verify the next action
   against a hidden answer key. Record whether compaction actually occurred.

Record acceptance failures, unsupported completion claims, elapsed time, input,
cached input, output, retries and human interventions separately. Repeat disputed
cases before changing a default. The four observational sessions are all high.
They do not provide a medium or max comparison.
