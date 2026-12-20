---
status: answered
priority: soon
area: fleet
tags: [continuation, ownership]
description: Who should coordinate a mixed Claude and Codex team overnight?
---
# Who should coordinate a mixed Claude and Codex team overnight?

Working comparison for the WSL fleet, 19 December 2026. See also
[continuation mechanisms](fleet-continuation.md) and [Astra settings](astra-workflow.md).

## Answer

For a new project with a broad brief, the reports give a reason to try Opus 5.5
coordinating GPT-6.3 Astra workers. A useful part of Shumer's method transfers to
either lead. Reread the original request, exercise the whole result and send any
gaps back to the owner. Passing component tests alone can miss the user's journey.

Jacob wants flexible roles. The assistant talking to him can also lead, or handle
discussion and independent checks while a separate lead manages execution.
Either provider can fill either role. Keep one accepted lead and treat a change as
a handover. Single-provider operation should work. Use Fable sparingly. The proposed split
is an experiment. We have no matched local comparison.

## Claims

- C1: Shumer preferred Opus supervising Astra after early access. for: [[fleet-shumer#^f1]]
- C2: Vox moved Astra to coding while Opus managed a mostly GPT team. for: [[fleet-vox#^f1]], [[fleet-vox#^f2]]
- C3: Vo reported sustained work and occasional loss of the wider objective. for: [[fleet-vo#^f1]], [[fleet-vo#^f2]]
- C4: Users report several role splits, including a preference for Astra as lead. for: [[fleet-mixed#^f1]], [[fleet-roles#^f1]], [[fleet-roles#^f2]], [[fleet-counter#^f1]]
- C5: Peer messages started most observed local turns in both windows. for: [[fleet-turns#^f1]], [[fleet-turns#^f2]]
- C6: Both local windows used Opus 5.5 and scheduled checks. for: [[fleet-turns#^f3]], [[fleet-turns#^f4]]
- C7 (inferred): Try a single lead with flexible roles and independent verification. from: C1, C2, C3, C4, C5, C6

## Source notes

- [Matt Shumer](../sources/fleet-shumer.md), [Vox](../sources/fleet-vox.md)
  and [Claire Vo](../sources/fleet-vo.md) describe their own runs.
- [Mixed reviews](../sources/fleet-mixed.md), [different role splits](../sources/fleet-roles.md)
  and [an Astra preference](../sources/fleet-counter.md) cover the forum examples.
- [Local counts](../sources/fleet-turns.md) record what started each turn.

## Local evidence

MeioSim Claude Code coordinator, December 2026. Times are GMT, end exclusive.

| Window | Turns | Peer | Scheduled | User | Handover | Sum of turn durations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 9 Dec 19:33 to 23:30 | 88 | 63 | 14 | 7 | 4 | 38 min 57 s |
| 12 Dec 01:00 to 05:00 | 41 | 23 | 18 | 0 | 0 | 6 min 28 s |

A continuous 17:00 to 21:00 sample was unavailable. Four evening transcripts and
one overnight transcript used Claude Code 2.1.340/341 and 2.1.346 respectively.
Group by completed turn_duration records. Classify the first input, excluding
tool results, reminder text and messages queued within an existing turn. Compare
scheduled_task_fire events with the scheduled prompts. All 14 evening checks
recurred every quarter hour. Overnight there were 16 recurring and two one-off
checks. There was no explicit /loop invocation in these samples. The duration
sum covers the lead's recorded turns only. It excludes time between turns and
does not measure worker effort. Only aggregates are stored.

## Disagreements

The reports describe different work, tools, budgets and tests. Vo's run shows
Astra can sustain a bounded task. Vox's cases concern recognising a complete
result. Forum comments are self-selected and grouped as one evidence family.
There is no population estimate here. The local sample explains how Claude
resumed work and cannot establish which model would lead better.

## Open

Repeat the same disposable project with each provider leading. Keep the brief,
workers, wake conditions, budget and acceptance tests fixed. Compare complete
outcomes, user nudges, idle time with ready work, cost and duplicate work.
Favour whichever lead finishes reliably with less supervision. Drop the separate
conversation role if it loses instructions or adds more delay than it saves.
