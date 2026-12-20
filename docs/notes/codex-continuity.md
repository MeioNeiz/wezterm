# Codex follow-through in WezTerm, 19 December 2026

**Current status at 03:35 UTC.** The WoW handover succeeded. The original
receiver accepted in pane 35. Keep the source frozen. Earlier pending
observations below are historical. Do not repeat this claim.

Accepted by wezterm-continuity, native thread ending 4ac8, pane 33 at
03:02 UTC. Scope is WezTerm tooling only. No coordinator takeover, WoW
edits, pane messages, restarts, delegation or automatic continuation.

## Evidence

Fleet status and the checkpoint for codex-191d4b in pane 10 showed a
status question followed by direction to make small updates and research
visibility. The agent reported a plan with fixes and review outstanding.
After Jacob intervened it acknowledged stopping and said it would resume,
preserving the upload pause. It was busy at discovery. Activity alone
cannot establish that tests or review finished.

The roster gives the working directory. Fresh fleet JSON showed pane 33
in window 5, workspace wow, despite the WezTerm checkout. Pane 9 was in
window 4, workspace wezterm. The Codex same-project example anchors a tab
to the caller. The Claude fleet skill distinguishes cross-project work
with `--workspace auto`. Changing `--cwd` alone does not select a window.

The ordinary worker hook restores a thread note and project context. The
coordinator has additional instructions to check outstanding work before
finishing. A worker's Stop records the end of a turn. No evidence of an
explicit stop in the saved exchange. The checkpoint cannot establish
every event or why the model chose that response.

At 03:05 the pane 10 checkpoint reported local fixes, targeted regression
checks and six inspected images. The next checkpoint still listed more
research and a second review. These are reports from that worker. I did
not inspect addon files or independently verify those results.

At 03:07 pane 10 ended with the existing transfer marker at 72% context.
Fleet status showed the source frozen and a pending transfer to pane 49,
codex-191d4b-next. The receiver's Stop checkpoint reported that acceptance
failed because the fleet transfer lock was read-only. Both idle at 03:10.
The first plan-only stop and this later permission failure are distinct.
No evidence that the outstanding review finished. The upload pause stands.

## Changes

Jacob chose to leave pane 33 where it was. Updated future workspace guidance
in the linked hook and [the guide](../codex.md#launch-and-address-work).
No changes to launcher placement or to global instructions. The installed
[AGENTS.md chain](https://developers.openai.com/codex/guides/agents-md/)
loads on startup. The [hooks](https://developers.openai.com/codex/hooks/)
can supply advisory context on the next prompt and on recovery.

* `fleet/codex_fleet.py` now gives workers guidance on progress questions,
  carrying action through tests and review, and stopping for decisions.
  `cc-codex work open|blocked|paused|done TEXT` stores a bounded report
  under the registered UUID with an immediate checkpoint. It checks the
  foreground owner, directory, active turn, hold and transfer status.
  A normal Stop preserves open work and flags it without quoting task
  content. Interrupt or a change of starting directory pauses open work.
  The high-context warning advises native compaction when a successor's
  ability to accept is uncertain.
* `fleet/diagnostics.py` shows work alongside actual turn state and
  recognises a pending new Codex receiver by its registered launch token
  and target pane before a receiver UUID is recorded. Verified that
  `cc-codex status` showed work open here and awaiting acceptance on 49.
* `tests/continuity.py` exercises the hook and CLI in temporary homes and
  disposable terminals. The foreground command fixture in `tests/fleet.py`
  uses the real owner check. The Lua workspace fixture now loads the
  staging helper needed by the concurrently updated workspace reader.
  No GUI, Claude hook or other owner's launch logic changed here.

## Limits and next steps

Reports depend on the worker recording them. Neither a report nor an idle
turn proves completion. A fresh UUID has no inherited work report. Check
project notes and ownership first. If the sandbox cannot write the private
record, use authorised project notes. No forced turn, prompt delivery,
approval change, wake, live test or new scheduling mechanism. The existing
coordinator and transfer mechanisms retain their own separate controls.

Leave the source frozen. The named receiver needs authorised access to
complete the claim. If recovery is requested, recheck status and ownership
before following the [recovery guide](../codex.md#transfer-and-recovery).
Do not duplicate the work. At the next naturally authorised task compare
the recorded outcome, checks and outstanding decisions after a progress
question. The fixtures verify state and output, not future model choices.

## Verification at 03:11 UTC

121 passed across eight isolated suites. Continuity 8, fleet 28, context
11, coordinator loop 12, handover 24, observation 13, Codex UI 11 and
bridge 14. One additional coordinator case requires the Codex command
sandbox and skipped here. Early runs exposed missing staging dependencies
in the picker and saved-workspace fixtures during concurrent Lua edits.
Both passed individually and the full fleet suite passed on rerun.
Python compilation and whitespace checks passed. Reviewed the changes
and the current status of both handover panes. The claim remains pending.

## Follow-up after the two WezTerm closures

Jacob asked for the blocked handover to be investigated through recovery.
The same WezTerm thread resumed in pane 23 after the 03:18 closure and
in pane 26 after the 03:22 closure. Neither interrupted test process was
still running. The separate Windows typing test belongs to another worker.
The previous WoW processes disappeared. At 03:25 pane 10 belonged to an
unrelated session. The pending reservation still named the original
launch pane 49. Host mux checks have been intermittent.

Only the WezTerm tooling belongs to this thread. No live pane input, new
session, permission change, manual claim, cancellation or WoW edit. No
exception to the messaging restriction was received. The restoration
owner is handling session recovery.

### Receiver acceptance

A managed Codex worker previously had to write the transfer lock itself.
The new [claim and receipt procedure](../codex.md#newly-launched-codex-receiver-with-read-only-fleet-storage)
uses two read-only commands in the named receiver. The existing trusted
PostToolUse hook records a deliberate claim after the fleet's ordinary
checks. The receiver must verify a separate accepted receipt before it
works. Direct acceptance remains available with write access. No timer,
implicit acceptance or automatic continuation was added. Routine context
warnings recommend native compaction in the same thread.

The handover originally targeted receiver UUID
`01a28c44-881d-7113-9b71-1c843d777a8e`. The source UUID ends in 191d4b.
On an authorised warm resume in the same checkout, the receiver must
recheck the original brief, current assignment, holds and reservation.
Only that thread can make a fresh claim using the token from its brief.
The claim cannot be replayed after a restart or interruption. An old pane
number or matching name alone is insufficient. Keep the source frozen.
If cold or ownership is unclear, reconcile from a normal shell under the
recovery procedure. Do not launch duplicate work.

### Review

The restored receiver fixture initially lost its pending label when its
pane changed. The record now retains the original pane for a verified
warm native resume. Acceptance updates the pane under the transfer lock.
A failed command with a declaration in its output could also pass the
initial response check. The hook now rejects reported errors and checks
for the complete declaration line in command output. It ignores
unrelated tools and free-form replies. Tests also cover stale turns,
permissions, holds, source changes, invalid worktrees and mux failure.

The isolated tests simulate hook events, switch permissions on a scratch
lock and use disposable terminals. They do not prove live delivery of the
native tool response or acceptance by the WoW receiver. Verify status and
the receipt during the next authorised recovery.

### Verification at 03:28 UTC

133 passed across nine isolated suites. Receiver 12, continuity 8, fleet
28, handover 24, observation 13, context 11, coordinator loop 12, Codex UI
11 and bridge 14. One extra coordinator case requires a command sandbox
and skipped. The final receiver run supersedes the earlier 10-case run.
Python compilation, whitespace review and git diff --check passed.

At 03:28 the host mux check timed out. The local roster still showed
neither WoW UUID. Fleet status reported the reservation pending. Do not
infer that an apparently missing thread is safe to replace. The tooling
is complete. Live acceptance remains with the named receiver.

## DrvFS receiver recovery, 03:34 UTC

Jacob requested a tooling fix only. The live receiver is responsible
for reading the brief, checking the current task, restrictions and
worktree, and deciding whether to accept. No acceptance by this worker.

The original reservation names launch pane 49. Restore run 1797648484
saved the receiver idle in that pane, in wow, before its warm expiry.
The original and restored checkout paths differ only by case. Both are
directories and Path.samefile returned true even though resolve equality
failed. The registered foreground process in pane 35 explicitly resumed
the same UUID. Its process cwd identifies the same directory. The old
hook had discarded the pane binding. The new check derives it without
editing that record or the reservation.

### Recovery instructions for the receiver

**Completed at 03:34:31 UTC.** These steps document the recovery that
was available while pending. Do not replay them for this transfer.

1. Confirm the current roster still identifies the intended native UUID,
   worktree and workspace. Never rely on a pane number alone. Read the
   original brief and check the latest decisions, holds and upload pause.
2. The host can inspect eligibility without claiming. Run
   `cc-codex check-claim 01a28c44-881d-7113-9b71-1c843d777a8e`.
   An unavailable mux or a failed check means stop and inspect. A pending
   label alone does not prove the host can verify the current owner.
3. Only that registered receiver, after verifying scope, may run the
   following declaration alone from the assigned directory on a fresh
   authorised turn. It applies to the original pending reservation only.

   ```sh
   cc-codex claim 1038c7fd-7c09-4e75-ab2d-262d321cef5f
   ```

4. In a separate call the same receiver must verify the receipt.

   ```sh
   cc-codex receipt 1038c7fd-7c09-4e75-ab2d-262d321cef5f
   ```

   Continue only on a successful accepted receipt. Keep the source
   inactive. Do not replay a claim after acceptance. Never substitute
   another thread, override a hold or change the reservation manually.

### Outcome and verification

The first read-only host check reached the mux guard and timed out. A
bounded retry with `WZCLI_TIMEOUT=8` passed. The named receiver submitted
its own claim and separately verified the receipt. The transfer record
now says accepted at 03:34:31 UTC for the full UUID ending in 777a8e,
pane 35. The original launch was pane 49. The 03:35 fleet status agreed.
The receiver's checkpoint reports work resumed and the upload pause
preserved. I did not claim for it, change its files, initiate contact,
cancel or restart anything. The mux was still intermittent on the last
status check. Its timeout does not reverse the accepted receipt.

The failure reproduced in temporary terminals before the change. The fix
uses filesystem directory identity throughout the handover. Legacy null
bindings additionally require the case-only discrepancy, a unique warm
pre-resume snapshot, a matching token and a live foreground process
explicitly resuming the same native UUID. The host rechecks all of this
at acceptance. Missing evidence, conflicting rows, cold or rejected
resumes, holds and case-sensitive sibling directories fail closed.

For ordinary context pressure favour checkpointing and native compaction.
That keeps the same thread and owner. Reserve an explicit handover for an
authorised change of owner or fresh context. See [the recovery
procedure](../codex.md#codex-receiver-with-read-only-fleet-storage-or-a-changed-pane).

Final checks at 03:36 UTC passed across nine isolated suites. Receiver 19,
continuity 8, handover 24, fleet 28, observation 13, context 11, coordinator
loop 12, Codex UI 11 and bridge 14. Total 140 passed, one sandbox-only
coordinator check skipped. The final receiver run replaces the initial 17
cases in this count. Python compilation, whitespace and git diff --check
passed. Review confirmed no claim or reservation writes on the inspection
path. No remaining action for this transfer.
