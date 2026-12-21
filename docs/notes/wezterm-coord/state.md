# WezTerm tooling coordinator

## Now (19 Dec 04:30, Claude codex-integration-parity-with-claude, pane 48)

Jacob made this session the wezterm coordinator: watch MeioSim, fix the tooling it trips
on, make Codex feel like Claude without leaving its native ways, A/B the two on real
MeioSim work. The Codex-era entries below (pane 77) are history.

- Closed 11 finished panes 04:15. Kept the MeioSim team, meiolol-coord and
  session-crash-and-restore (state shell; guard says not stopped).
- MeioSim: meiosim-fable-coord (Claude lead, pane 45) restarted on the Fable deep
  review of all rebuild docs. meiosim-review-host (Codex leader, pane 33) unblocked and
  agreed the split. meiosim-explorer (pane 49) owns the architecture artifact
  (slug 682aa7ad-...). Usage: Jacob's 03:55 cap is about 4 agents each of Claude and
  Codex, careful with usage (replaced 03:40's "spend it all"). 11 Fable reviewers took
  personal from 3% to 84% by 04:33; dry ~04:38 until 08:20. Restart within the cap.
- Tomorrow, in order: Jacob's answers on the agent cap and on committing the Codex
  integration as one unit (fleet/, bin/cc-codex, tests/ and its hunks in bin/*); read the
  three agents' reports (bridge, codex-ux, ab-lead) and docs/notes/ab/; Ctrl+Shift+R if
  not yet done; trial 1 arm c and the Fable judge after 08:20, within the cap.
- Commits held for Jacob: the Codex integration was never committed, and a partial
  commit breaks the Mac's pull. Only 53524aa (bin/cc-ab, tests/ab.py, inert) went out.
- Fixed: `cc-spawn --workspace auto` now falls back to roster dirs (SSH panes report
  no cwd) and refuses to guess when wezterm doesn't answer.
- Arm b of the A/B: `CC_CODEX_GUIDANCE=b` via cc-spawn, persisted in the Codex record,
  `WORKER_B` and `COORDINATOR_B`. Why: docs/notes/ab/README.md. Five suites pass.
- Agents: wezterm-ab-lead (63) runs the trials; wezterm-bridge (65) owns GUI stalls
  (cli list took 20-42 s at 04:25) and the bridge false negative; wezterm-codex-ux (68)
  owns paste-without-Enter, placement, focus, handover vs compaction, docs/codex.md.
- Open for Jacob: Ctrl+Shift+R in WezTerm (bridge confirmed GUI 29988 runs the pre-03:50
  config). The "orphan" pid 223 is the WSL sshd listener, a cc-fleet misreport: never kill
  it (bridge is fixing the owner walk).


## Now

Latest at 02:47 UTC. See the status and bridge entry below. The active
tooling lead is still pane 77. The other team's handover to 127 has already
been accepted. Never repeat the proposed transfer to 122.

Jacob appointed this native thread. It resumed in interactive pane 77 in
workspace wezterm. Host roster, peers, workspace and vacancy checked before
`cc-codex coord takeover --vacant` succeeded. Read the ledger and
`cc-codex status` on recovery. Never infer ownership from a pane number.
Preserve the dirty integration baseline, native config and concurrent work.
No commits, publishing, permission or trust changes. No batch or internal agents.

Jacob subsequently authorised one separate MeioSim successor. The cold,
idle Claude source was reserved and left open. The fresh interactive Codex
tab in pane 82 accepted and claimed its own project ledger. Its leader role,
model and effective window are visible. Do not duplicate that work, contact
live sessions or run other projects. All further work here is tooling only.

## Queue in priority order

1. Implemented active and idle context, effective windows, model and role
   policy, stale and compact guards. See docs/context-evaluation.md. The
   original pane 62 observation was a missing projection. The full record
   had 13,070 of 258,400. Old idle records remain readable without touching
   those sessions. Native TUI handled separately by Jacob.
2. Implemented host and sandbox diagnostics, duplicate map and dead PID
   filtering. Installed missing bridge checker links. Initial timed probe
   failed once, normal host recheck passed. Claude enum extraction and the
   upstream survey remain separate issues.
3. Fixed all reproduced handover cases. Original suite 28/28 and review
   24/24 plus 8/8 context cases on host with disposable terminals and
   a simulated mux. Picker now filters by HOME after the real new leader
   exposed a collision with the test team. Bridge fixtures 13/13.
   Hook tests, ShellCheck error level, syntax, native and forced Windows
   ls-fonts and git diff --check passed.
4. Documentation and replay recorded in docs/context-evaluation.md.
   Future trials should use matched, authorised interactions. Do not infer
   a quality threshold from window size or replay a live assignment.

Pane 73 owned the optional TUI installer and docs, 74 the handover review
and tests, 75 the bridge checker and tests. Their work is present. No
further assignments sent. Keep the private ledger and projection local.


## Live review

At 01:07 the accepted coordinator finished its initial review. It is idle
with the review and baseline dependencies recorded. At 01:08 the prior
Claude schedule fired. The reservation blocked the prompt. No timer was
changed. A separate pre-hook thread in pane 31 was interrupted, low effort
with manual review. Verified from the native thread's recorded output and
turn settings. Do not continue it. Both registered coordinators recorded
Astra high with automatic review. During the investigation Jacob asked
to minimise questions and permission interruptions. Do local checks first.
No host escalations after that request.

Corrected false approval alerts on automatic review and repeated context
warnings on new prompts. Added effort, reviewer and ledger role to diagnosis.
Focused local reruns passed, including the two added regressions for manual
versus automatic review and warning repetition. The full host suite preceded
those last changes. No actual TUI permission dialogue was captured.

Next evidence needed is a matched quality comparison if separately authorised,
including natural compaction. Keep the provisional margins meantime. No
additional worker or live task is pending in the tooling ledger.

## 01:20 continuation

Jacob asked why progress had stopped and authorised judgement on one
continuation. Confirmed the accepted leader in pane 82, same UUID, warm,
idle and empty prompt. One guarded wz send --enter to meiosim-coord-next
started its second turn. Verified matching request, busy state and fresh
Astra high telemetry. Do not resend. It owns the missing-seed regression,
levelling metrics and refusal-case audit in isolated scratch space, followed
by remaining unblocked coordinator work. The original source stays frozen.

Observation for follow-up: the native footer showed 42% used while the
last measured request was 114447 / 258400 (44% floored). The fleet shows
the raw last request fraction. Do not invent an adjustment to reproduce the
native display. Keep native settings untouched.

## 01:45 new active task

Jacob requests a working Codex coordinator loop in this checkout only.
MeioSim paused. No live deployments, launches, input to panes, other projects,
internal agents, trust changes, commits or pushes. Only isolated tests.
Reverified same leader and ledger, read review, notes and dirty paths. Pane
74 is active independently. Preserve concurrent edits. No host requests.
Baseline: manual coord dispatch, result, collect, verify, resolve exist.
Implement authorised visible dispatch, progress, collection, independent
checks, blocked/stale reasons, safe retry/reassignment, automatic continuation
on completion, idle and restart, accepted succession exactly once. Fix forced
--ask in Codex transfers while retaining workspace sandbox. Add tests and docs.
Current context over 93%. Native compaction should carry this forward.

## Coordinator loop, 19 December

This supersedes the 01:45 implementation queue. Same registered tooling lead
in pane 77. Read docs/coordinator.md and the ledger on recovery. No live
deployments, work outside the checkout, permission or trust changes, pane
input, delegation, commits or pushes. Keep MeioSim paused.

Implemented an opt-in foreground watch with fixed guarded continuation,
per-session event deduplication, explicit uncertain delivery, fresh reply
checks, operator or leader ownership, pending transfer freeze and one
idempotent accepted takeover. The watcher follows a restarted leader while
its operator shell lives. The host must actually see the mux. A stopped
watcher needs starting again. Worker responses cannot supply verification
commands. An interrupted check keeps its lock while a child is alive.
Stale reports prompt investigation. Reassignment needs reconciliation and
a distinct attempt. Decision keys stay open across transfer.

Global config already selected never and auto_review. The old managed
transfer added --ask, forcing on-request. Managed Codex launches now retain
the workspace sandbox and configured policy and reviewer even when the
optional full-access marker exists. Explicit --ask is still available.
No settings were edited. This gives no extra host access.

Nine isolated loop tests passed. Two watchers raced for one continuation.
The failed worker was reassigned, the late result refused and the accepted
successor verified the replacement. Tested native interruption, stale reply
timestamps, cold and held workers or leaders, missing acknowledgement,
restart, supervisor loss and the actual sandbox takeover refusal.
The fixture models host visibility for coordinator and acceptance commands
in a temporary home. Its fake mux never reaches the live desktop.
Next evidence, only if separately authorised, is a disposable live test of
the rendered prompt, native turn receipt and host dispatch under the
configured policy. No live watcher or new task was started here.

Final isolated rerun passed 71 cases. Loop 9, fleet 28, context 10 and
handover 24. Syntax checks, ShellCheck at error level and git diff --check
passed. The fixture timestamps its newly generated roster two seconds
before the test clock to avoid intermittent clock skew. The production
expiry and sandbox checks are unchanged.

## 02:14 continuity and monitoring

Jacob now requests ongoing read-only observation of the new coordinator and
tooling improvements towards Claude continuity, including cooperation with
other agents. Keep tooling changes in this checkout. Preserve existing work
and independent UI and performance edits. No internal agents, trust changes,
live deployments, restarting sessions, commits or pushes. Do not dispatch a
duplicate, wake the old lead or type into unverified sessions.

The new thread titled Continue coordinator transcript work started at 02:12
UTC, UUID 01a28c11-c10d-7932-8e8b-003e25bbcf40, native CLI 0.179.0,
high and auto_review. It has native turn history but no fleet registration.
The pane 29 picker hint is insufficient proof. Pane 82 is the older idle
leader. Observe native metadata only, check the roster and avoid claiming
leadership over other projects. Monitor session 39457 polls this history
every ten seconds for a bounded period while tooling work proceeds.

Verified the previous Claude scheduler in its private native metadata.
CronCreate recurring 7,22,37,52 * * * * with a separate one-off. 11 timer
fires through 01:24. No claim each fire led to completed work. Native Codex
Goal absent on this tooling thread. Stable schema has 110 requests including
three goal methods. Research logged via josearch, fleet-continuation, lint
clean. Mixed workers test passed, including one wake, independent results,
then accepted Claude leadership with the Codex watcher refusing to type.
Implemented coord step, private one-turn Stop opt-in and tests. No live
opt-in. Finish safety review, read-only native observation, docs and reruns.

## 02:20 monitoring checkpoint

The new native thread reported respecting the older coordinator's ownership
and doing isolated checks. It remains unregistered. The default launch hint
for pane 29 is consistent with a possible shared server but does not prove
the mapping. Thread observation at 02:20 found 135142/258400 and a running
first turn. Use cc-codex observe with the UUID above and verify the roster
separately. No new live worker launch, input, takeover or changed trust.
Pane 117 is doing user-directed picker accuracy work. Host adoption without
input succeeded. Collect only after a fresh Stop. Verify via coord verify
picker-accuracy -- python3 -B tests/fleet.py Fleet.test_workspace_picker.
Our part of the shared fixture covers launch mode flags. Preserve other edits.

The six suites passed 86 tests. Added the missing caller diagnosis and
reran three observation, two fleet and two handover cases, all passed.
The new ready step, interruption, stale observer and Stop tests run in
disposable homes. All changes remain uncommitted. Tooling ledger steps
track work independently of delegated tasks.

## 02:21 host and peer verification

Host-verified adoption and collection succeeded for pane 117. The fresh
reply reported picker accuracy improvements. Independent verification
passed Fleet.test_workspace_picker and Fleet.test_claude_busy_and_lua.
The 2s bridge probe timed out, then cc-codex status on the authorised host
reached all 23 panes. Pane 29 had a default launch, no verified registration.
The new coordinator thread was active and reported the bridge unavailable
in its own environment. Its work remains observational here. No direct
messages, launches or changes to live sessions.

## Cold status and ongoing observation

The 02:26 observation found the same unregistered UUID still working in
its first turn, high effort, 196760/258400. It reported its isolated suite
passed. This is peer evidence, not independently verified project work.
The earlier idle leader has an activity clock of 01:26:47 UTC with fallback
expiry at 02:26:47. Diagnostics now use the same cold deadline as the guard.
The four observation tests, three focused fleet regressions and ten context
cases passed. No cold session was woken.

## 02:29 first observed turn completed

The older lead crossed the one-hour cutoff at 02:26:47 UTC. Its host
snapshot then explicitly displayed cold, fresh handover required. Do not
resume or wake it. The new thread recorded task_complete at 02:29:13
after 130 token records with a final sample of 212347/258400 (82%).
It reported completing isolated checks and preparing review material.
It also reported no usable live bridge with workspace-write and never.
We verified that host access was possible for this tooling thread and that
the new UUID was unregistered. No confirmed routing target, handover or
permission changes. A launch hint cannot prove what selected the policy.
Continue monitoring the native UUID if it resumes. A fresh supervised
handover would require explicit authorisation and a verified eligible
receiver. Keep the two copies separate. No live scheduler installed.

## 02:47 status and bridge

* The second observed native turn completed at 02:30:02. Further activity
  resumed on that unregistered UUID. Pane 122 is a separate registered worker.
  The other team initiated a transfer from 82 to 127, recorded pending at
  02:38:05. We observed acceptance and checked that the receiver held the
  ledger. The cold source stays frozen. The registered leader UUID is
  `01a28c29-5680-7b72-84d0-5f14b5f0323e`. Use `cc-codex observe UUID` to
  check native progress, then verify the host roster and transfer separately.
  The coordinator and workers 128 and 129 showed recent measured requests.
  No input, launch, transfer or deployment by this tooling thread.
* At 02:31 the board returned four rows from a 90-minute-old cache. A
  detached refresh left an abandoned lock. Bounded the cache, compared
  identities and states with fleet-live and kept interactive refresh
  attached. The corrected board showed 11 registered sessions including
  nine Codex agents with percentages matching the fleet. Direct host
  discovery at 02:45 returned 14 sessions including 12 Codex measurements.
  The host mux was then unavailable and workspace was correctly unknown.
* The WSL list watchdog killed a wrapper and left its child holding a pipe.
  Verified the isolated diagnostic group and stopped only that stalled query.
  Linux list calls now have a group deadline. The board retains its cache on
  failure. A fresh check returned an explicit timeout, including at 20s.
  An expired sandbox snapshot cannot establish activity or vacancy. Check
  the host without assuming the GUI has recovered. The open ledger step
  `mux-recovery` is blocked until the GUI responds. Recheck the bridge,
  snapshot age and board against host processes. Avoid repeated slow probes.
  Do not restart or send input. No live scheduler installed.
* `cc-codex status` now distinguishes closed panes, inactive registrations,
  holds, frozen sources and pending receivers. An invalid ledger uses a
  conservative warning budget and cannot confer leadership or arm a transfer.
  Two native compactions observed in this thread. The paired counts are in
  docs/context-evaluation.md and the josearch store. No model quality claims.
* 113 isolated tests passed across observation (13), context (11), Codex UI
  (11), fleet (28), coordinator loop (13), handover (24), bridge (13).
  ShellCheck error level, Bash syntax, git diff --check and josearch lint
  passed. Preserve concurrent shell, footer and picker edits. No commits.
