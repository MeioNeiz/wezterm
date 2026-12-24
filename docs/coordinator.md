# Coordinating a project from Codex

Use a registered interactive session in the shared project checkout and its
existing WezTerm workspace. Follow [the WSL activation guide](codex.md).
Run commands from the project root. Review and status are read-only.
Takeover and dispatch need host process visibility and a working WezTerm CLI.
If a command sandbox cannot see the mux, stop at review and use the normal
authorised host execution route for the registered session. Do not export
someone else's thread ID, change permissions or simulate a registration.

For a quick ledger index use `cc-codex coord status --brief`. The same index
goes to coordinators in the opt-in `CC_CODEX_GUIDANCE=short` trial.
It lists pending decisions, recent updates, open steps and task counts.
Task names appear in reverse creation order within each state. The index
marks omissions and skips live roster checks. Check full status before acting,
especially when a recorded pause or assignment may have changed.

## Before a transfer

Check `cc-codex status` and `cc-codex coord status` first. If the named
source already has a transfer, continue only in its accepted successor.
The example below describes the first import. Never repeat it on a live
team. A coordinator running an approved Bash command can show waiting for
Bash. Only the issuing tab and UUID may use that state for leadership.
It cannot authorise a message to another waiting session.

## Take over MeioSim

Only do this when Jacob requests a real change of lead. In a WSL shell in the
same workspace, inspect the roster, holds, active tasks and previous transfers.
Check other terminals and the current coordinator's own confirmation too.
An absent registry row alone cannot establish a vacancy.

```sh
cd ~/Projects/MeioSimEngine
cc-codex coord review
cc-roster
cc-peers
cc-codex status
cc-handover meiosim-coord --new --tab --codex --dry-run
```

At an agreed stopping point, the existing lead must have saved its current
decisions, owners, blockers, checks and next steps. With the source idle, use
the operator shell to send the explicit brief to a fresh visible tab.

```sh
cc-handover meiosim-coord --new --tab --codex --why 'Take over as project coordinator. Review TEAM, state and the ledger. Accept, then claim leadership before any work.'
```

The generated name normally ends in `-next`. In the receiver read the brief,
inspect the checkout, then use the supplied token. For the **first** import,
supply the agreed current goal in place of GOAL.

```sh
cc-codex accept TOKEN
cc-codex coord review
cc-codex coord takeover --goal 'GOAL'
cc-codex coord status
```

For a project with a ledger, `cc-codex coord takeover` retains the goal and
all assignments. A held or pending source stays frozen. Only the recorded
native session or its accepted successor can lead. An unrelated fork, a
matching title or a second claim cannot replace it. Keep the old pane open
and inactive. If creating a team with **no** prior ledger and no current
leader, use `cc-codex coord takeover --vacant --goal 'GOAL' --brief FILE`
after verifying the vacancy. Omit `--brief` if there is none. This cannot
override an existing leader.

If the host snapshot expires, status and review can still print the saved
ledger. They exit with an error before claiming a leader is absent or
evaluating dispatch. Check the host roster through the authorised route.
When the GUI times out, process and context observations remain useful
for progress monitoring. Leave any operation requiring the mux blocked
until it is reachable. See [board diagnostics](cc-board.md).

## Reconstruct the plan

Review reads CLAUDE.md, AGENTS.md, rules, TEAM, PLAN, the redesign plan,
ranked area plans, decisions, owner notes, prior handover, Git status and
registered peers with their notes. Read any truncated sections in full.
Read the newest “Now” entries first. Check TEAM's dated priority changes
before relying on earlier restart instructions. Separate Jacob's decided J
items from open Q items. Match every outstanding item to its owner, current
changes, evidence, dependencies, holds and next check. Check the actual diff
and commits. Only the path owner edits their files. Record that understanding
with `coord update` and `coord plan`. Keep the project's decision and team
documents current under its normal ownership rules. The commands never
rewrite those source documents, change timers or revive old jobs.

## Work a queue

These examples use a fictional project. Replace the names, checks and
evidence. Plan each task once. Use stable, lower-case task and worker names.

```sh
cc-codex coord update 'Decision D3 retained. Baseline pending independent verification.'
cc-codex coord plan core sim-core 'Check the baseline in your owned paths'
cc-codex coord dispatch core --adopt
cc-codex coord plan data sim-data 'Check the input fixtures and give the evidence path'
cc-codex coord dispatch data --new codex --dry-run
cc-codex coord dispatch data --new codex
cc-codex coord plan review sim-review 'Review the baseline changes without edits'
cc-codex coord dispatch review --new claude
cc-codex coord status
```

* Adopt work already under way without sending anything. For a distinct
  authorised assignment to an idle worker with an empty prompt, use
  `dispatch TASK --existing`. It checks the name, worktree, workspace,
  warmth and hold, then uses the registered UUID for delivery.
* New tabs use `cc-spawn --tab --from` with the current leader's pane,
  worktree and worker name. Both run on host permissions: Claude with
  `--dangerously-skip-permissions`, Codex with the full-access marker's `--yolo`.
  Codex inherits the configured effort unless explicitly overridden.
  No internal delegation.
* A plan records the owner's TEAM row when present. A change blocks dispatch
  until the lead checks the new scope and records it with `resolve`. The
  ledger prevents duplicate task IDs, outstanding owners and exact duplicate
  briefs. The coordinator must check for overlapping paths and similar work.
* Workers use the attempt code from their brief. For example,
  `cc-codex coord result data ATTEMPT progress '9/12 cases pass'`, then
  `cc-codex coord result data ATTEMPT done '12/12 passed, see docs/notes/sim-data/check.md'`.
  Other states are `blocked` and `failed`. Use the project status format
  and `cc-note status` too. For adopted work, inspect `wz last NAME`
  and use `cc-codex coord collect core done` only after checking a fresh
  worker response. Claude needs a dated assistant reply after the attempt
  and latest progress. Codex needs a matching Stop record. A fresh native
  interruption can be collected as `failed`. A new Codex worker must first
  report to bind its native ID. An old reply after restart cannot establish
  completion.
* Independently inspect the diff, provenance and claimed output. Run a
  suitable check from the leader, for example
  `cc-codex coord verify data -- python3 -m unittest tests.test_data`.
  Supply the check yourself. Worker text is never executed. Use a command
  that exits non-zero on any failing criterion, including forbidden warnings.
  For MeioSim follow its isolated build, path and memory rules.
* After fixing a blocker, use `cc-codex coord resolve data 'Restored the missing fixture'`.
  This reopens planning without dispatch. Recheck the worker, then adopt or
  dispatch exactly once. Use `coord update` for decisions, blockers and next
  steps. Run `cc-codex coord report` to refresh shared status and cc-note.
  Report verified results, remaining work, owners and decisions needed
  directly to Jacob in the coordinator tab.


## Agents in T3

Leader and workers may be T3 threads, mixed with terminals. The commands are the same.

* The ledger follows a T3 agent by its thread and asks T3 at each command. A closed pane
  or a missing roster row says nothing about it. While T3 does not answer, commands that
  need it refuse and status says so.
* `dispatch --new` starts where `~/.config/wezterm/t3-default` says, a terminal without it.
  `--existing` gives one queued turn, never keys, to an idle thread with no queue.
* After an uncertain delivery `dispatch --adopt` asks T3 whether the assignment arrived.
  `--existing` may repeat it: T3 takes the same attempt once.
* `resolve --stopped` needs the thread archived or deleted.
* `watch --wake` continues a T3 leader, Codex or Claude. `step --on-stop` does not exist
  there. A T3 Codex gets no coordinator reminder after compaction: run `coord review`.
* A first takeover needs the thread open in a pane, for the workspace.

## When MeioSim checks queue on WSL

From the shared checkout run `cc-codex coord builds`. One host snapshot shows
check PIDs oldest first, elapsed time, phase, roster state, bound task and
ready leader steps. Keep each attempt reserved, even if its pane shows idle.
An unresolved check needs reconciliation. Leave holds and transfers alone.
Review the [build queue notes](notes/wezterm-build-waits.md) for limits.

While a check runs, continue independent work within the agreed scope. If
only builds remain, `cc-codex coord builds --wait 900` waits once for an
observed wrapper to exit or the timeout. Inspect the saved result and fresh
worker evidence before collecting or resolving. This command cannot tell
whether the check passed.

## Work the coordinator owns

Read the [continuation comparison](../research/questions/fleet-continuation.md).
Keep the next executable step visible, even with zero workers. State the
finish condition and check. Finish ready work in the current turn. A status
update alone is not a stopping point. Before finishing, record the evidence
or the specific blocker. These are self-reports, separate from verified
worker results. A step key cannot also be a worker assignment.

```sh
cc-codex coord step replay ready 'Replay the failed case and compare both outputs'
cc-codex coord step replay blocked 'Missing reference file, other checks continue'
cc-codex coord step replay ready 'Reference restored, run both checks'
cc-codex coord step replay done 'Both exited zero, comparison saved in notes'
```

Ready steps survive compaction, session restart and accepted takeover. A
running authorised watcher can wake an idle lead once for each changed
ready step. A blocked step stays visible without prompting. A goal in the
ledger does not activate a native [Codex Goal](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex).
For a long objective with clear acceptance criteria, an explicit native
`/goal` can keep the thread working across turns. Use a single mechanism for
each continuation. Do not stack schedulers.

For a single bounded follow-up when expressly authorised, the Codex leader
can use `coord step replay ready 'Check the corrected output' --on-stop`
from an active turn with normal host access. This uses the existing
[Stop hook](https://learn.chatgpt.com/docs/hooks) and a private ticket for
that exact thread, session start, prompt and step revision. No worker text
is copied into the prompt. The first Stop consumes the ticket. A hold,
transfer, pending decision, changed step, background work, question ending
in a question mark, stale or missing measurement, handover threshold or
already continued turn suppresses the request. Interrupting, starting a
new prompt or restarting invalidates it. An opted-in step does not also
trigger a watcher wake. The step transfers with the ledger. The ticket
does not. If native continuation is unavailable, review status before
selecting another method. A hook output is a request, not delivery proof.

## Observing a thread without taking ownership

```sh
cc-codex observe THREAD_UUID
cc-codex observe THREAD_UUID --follow --interval 10
```

This reads complete native history events and reports changes without
altering the thread. It checks the header UUID. It can distinguish a started
turn, completion and interruption even if hooks never registered the TUI.
An open turn without activity for five minutes is uncertain. Context expires
separately. A token record count is not a request or completion count.
The observer never attributes a thread to a pane using a directory or title.
A record on disk still needs live roster verification before messaging.
An observed thread cannot replace a registered leader without an accepted
transfer. Stop the foreground observation with Ctrl+C.

## Automatic continuation

Use a normal authorised WSL operator shell in the same WezTerm workspace and
checkout. The following commands are alternatives. The first is an inspection.
The second authorises one foreground watcher to send fixed continuation prompts
to the registered Codex leader. Use it only for an approved queue.

```sh
cc-codex coord watch --once
cc-codex coord watch --wake --interval 15 --stale 900
```

Without `--wake`, the watcher only reports changes. Stop it with Ctrl+C.
There is no installed service or startup job. An operator watcher stays up
across leader restarts and follows the accepted chain after the named receiver
runs `coord takeover`. An instance run by the previous leader retires on a
leadership change. After a shell or machine restart, start the authorised
watcher again. The ledger retains delivery history. Neither mode starts a
stopped or cold session. A sandbox snapshot cannot authorise a host action.

The watcher reports task progress, failures, missing registrations, holds,
dialogs and stale reports. The default 900 seconds measures time since the
assignment or last report. It is a review threshold, never proof of death.
New registrations have a minute to appear. Use `coord status --stale 900`
to inspect the same signals. An idle worker with new activity needs inspection.
A reply or a successful dispatch alone cannot verify work.

On a new actionable event or a resumed leader with outstanding work, the
watcher waits for a warm idle leader with a verified UUID, foreground process,
pane, checkout and workspace. It reserves delivery under the ledger and
transfer locks. `wz send --idle --enter` checks the empty input line at
delivery and rechecks idle state, ownership, warmth and holds before Enter.
An unknown prompt layout can block delivery. No screen polling is used for
session status. The prompt is fixed and contains no worker output. A mux
acknowledgement records a send. The watcher waits for new prompt activity
before another event can wake the same session. It does not repeat a wake on
each Stop. A partial send leaves an uncertain reservation. Inspect the pane
and ledger, resolve any draft manually, then record the outcome from the
leader with `cc-codex coord acknowledge 'Evidence and action taken'`.
Acknowledging consumes that event without resending.

The **leader** reads the evidence, works the queue, chooses independent checks
and requests only decisions that need Jacob. The watcher never executes a
command from a report or the ledger. It cannot authorise another dispatch.
An explicit check can wait for a particular attempt while other workers
continue reporting. Supply the timeout before the task name.

```sh
cc-codex coord verify --wait 300 data -- python3 -m unittest tests.test_data
cc-codex coord decision dataset 'Which of the two licensed datasets may we use?'
cc-codex coord report
cc-codex coord decide dataset 'Jacob selected the existing licensed sample'
```

Use `decision` only for unresolved choices and `decide` after receiving the
answer. Keep the affected task blocked until then. Open choices survive
handover and appear in status and the shared report. Keep routine technical
recovery in task history. A check has a separate five minute execution limit.
A failed check records its exit and output. A lost supervisor leaves
`checking`. After inspecting the processes and output, use
`cc-codex coord recover-check data 'Confirmed interrupted check stopped'`
and verify again. Recovery refuses while a project check holds the lock.
If the lead changes mid-check, its output is evidence for the new lead to review.

## Recovery

The ledger is `docs/notes/.fleet-coordinator.json` in the shared checkout.
The readable projection is `docs/notes/<coordinator>/fleet-status.md`.
Keep these private local files out of commits. Leadership is scoped to that
checkout. Do not start a second team from a clone or separate worktree.
After compaction or restart, run `cc-codex status`, `cc-codex coord review`
and `cc-codex coord status`. Confirm the current UUID, paths, workspace,
sessions and outstanding attempts. A resumed thread retains its role.
For a stopped cold leader, use the operator shell in the same workspace and
`cc-handover UUID --new --tab --codex`, then accept and take over as above.
Use explicit provider selection for a fresh Claude receiver as well.
Never resume an accepted source.

Dispatch saves an uncertain attempt before contacting the mux. No automatic
retry occurs. Check the pane, roster, worker notes and worktree. If the
matching worker received it, `dispatch TASK --adopt` can reconcile the
uncertain delivery without another message. If confirmed stopped, use
`cc-codex coord resolve TASK --stopped 'Evidence that the attempt stopped'`.
A remaining worker, pane, pending transfer or ambiguous new pane can block
this. Reconcile the original work first. Never delete the ledger to retry.
An absent or expired host roster, unavailable mux or unregistered terminal
cannot authorise dispatch.

For a reported failure or blocker, wait for the original worker to stop.
Verify its changes and record what makes a retry safe. Reassignment is a
new plan, with a new attempt on dispatch. It does not send a prompt by itself.

```sh
cc-codex coord resolve data --owner sim-repair 'Worker stopped, reviewed partial output and TEAM change'
cc-codex coord dispatch data --existing --dry-run
cc-codex coord dispatch data --existing
```

Use `--stopped` only with evidence of a vanished attempt. A live or held
worker, a pending transfer or unresolved delivery blocks automatic reuse.
A stale timeout alone never releases an owner. A late result with the old
attempt cannot close a replacement task.

## Isolated exercise

Run `python3 -B tests/observation.py`, `python3 -B tests/coordinator_loop.py`,
`python3 -B tests/fleet.py`,
`python3 -B tests/context.py` and `python3 -B tests/handover_live_cases.py`
from this checkout on Linux. They use temporary homes, real disposable PTYs
and a simulated mux. Inside a Codex command sandbox the fixture models host
visibility for coordinator and acceptance commands. A separate test checks
the real sandbox refusal. No provider session or live GUI is exercised.
