---
status: open
priority: soon
area: fleet
tags: [continuation, ownership]
description: How can Claude and Codex continue shared work with one coordinator?
---
# How can Claude and Codex continue shared work with one coordinator?

Feeds: docs/coordinator.md and the WSL coordinator loop.

## Answer

Keep a named outcome and an observable finish for each leader step. Finish
ready work within the turn. For a large explicit native Goal, use the thread's
own evidence checks. A project ledger goal alone does not enable that feature.
An opted-in Stop response can ask for a bounded extra turn. Use a separate
observer for worker events that happen after the leader goes idle. Give one
leader control of dispatch, independent checks and retries (C1 to C8).

## Claims

- C1: The former Claude lead used a session timer every 15 minutes. for: [[fleet-observations#^f1]], [[fleet-observations#^f2]], [[claude-scheduler#^f1]]
- C2: A timer needs a running idle Claude session. for: [[claude-scheduler#^f2]]
- C3: Codex Goals track a bounded objective across turns. for: [[codex-goals#^f1]], [[codex-goals#^f2]]
- C4: The recorded project goal coexisted with no active native Goal. for: [[fleet-observations#^f3]]
- C5: Stop can request continuation and signal recursion. for: [[codex-stop#^f1]], [[codex-stop#^f2]]
- C6: The app documents in-chat scheduling with separate local execution requirements. for: [[codex-schedules#^f1]], [[codex-schedules#^f2]]
- C7: The mixed-provider test preserved reports across a leadership change. for: [[fleet-observations#^f4]]
- C8 (inferred): Separate active work, idle waiting and project ownership. from: C1, C2, C3, C4, C5, C6, C7

## Disagreements

Counting timer events overstates completed work. The transcript recorded
11 fires by 01:24 UTC. A fired schedule can still meet a held or transferred
source. A new chat or a queued message does not prove a visible terminal
accepted work. The CLI advertised local automation and Goals. The stable
app-server request schema exposed goal methods and no named cron method.
Neither observation proves a schedule can reach this exact WSL session.

## Open

- Test a bounded goal, a guarded Stop and an idle event separately in authorised
  disposable visible tabs. Never place competing schedulers on the same lead.
- Compare equal work with a known acceptance test. Count independent successes,
  user nudges, approval waits, interruptions, idle time with ready work, tokens
  and duplicate attempts. Separate provider failures from legitimate stops.
- Check pending transfer, acceptance, restart and a late result in both directions.
  Keep the retired source frozen, with no replay even if its old timer fires.
- Check whether a native schedule can retain the exact visible UUID, host access
  and checkout with the user's policy. Unregistered history is observation only.
