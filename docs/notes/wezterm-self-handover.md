# Coordinator self-handover, 21 December 2026 UTC

## What happened

Personal Claude Opus leader `meiosim-opus-coord` in MeioSimEngine, pane 17,
`6d5c3acb-b360-42e1-aee4-fe9803cb6c83`, received the context warnings.
At 23:22 the reported last receipt was inbound `21a2e423` at 22:06.
There was no outbound named reservation on first inspection. The installed
personal hooks and status line point into this checkout. The settings register
UserPromptSubmit for attendance and holds, PostToolUse for warnings (5s),
Stop for pane state and a 2s status line refresh. No private budget override
was present. The hook output in the transcript confirms delivery.

| First warning | UTC | Measured input | Reported share |
| --- | --- | ---: | ---: |
| Save | 22:11:57 | 120k | 12% |
| Plan transfer | 22:18:13 | 161k | 16% |
| Urgent | 22:37:04 | 200k | 20% |
| Last observed repeat | 23:22:43 | 410k | 41% |

The ledger UUID selected the coordinator thresholds. For `claude-opus-5-5`
on 1,000,000 tokens, 45/60/75% or the lower 120/160/200k caps apply.
Workers get 55/70/85% capped at 150/200/250k. The hook also tests Claude's
reported percentage directly. It uses samples up to 300 seconds old and
repeats at 25k intervals above firm and 10k buckets at urgent. There were
25 distinct warning sizes through 410k, all with attended advice. The
last cache read showed 417,491 tokens and 42%. The old nag record was
`3000041 claude-opus-5-5/1000000`.

The previous Claude hook only advised the model. It had no Stop dispatch.
Context pressure alone grants no permission to launch. The evidence cannot
establish why the model deferred. The attended advice recommended
`cc-handover --new --keep`. Both that and plain `--new` took the legacy
Claude path. At 23:23 the source became `-old` and the name moved to
`e4e896c7-b52a-4efe-aca7-01e5f1b67662` in pane 51 without the required
transfer token. Refusing takeover protected single leadership. Explicit
`--claude` selected the named path, but its stopped-source check precluded
calling it mid-turn. These were routing and follow-through defects.
There was no evidence of an external hook configuration failure.

The requester separately reported recovery from the closed source by named
transfer, acceptance by `e4e896c7` and a single checker. This investigation
made no live transfer, message, service, settings, trust or account change.

## Behaviour after the fix

* A ledger leader uses named transfer for `--new` and `--to`. Hand over a
  leader separately. The sender stays open and inactive even with `--keep`.
  No renaming, delayed close or `--again` bypass. A fresh live Claude leader
  transfer pins its source login by default, avoiding folder fallback.
* After saving notes and finishing active checks, an authorised busy Claude
  leader can run `cc-handover --new --tab --claude` and end the turn. That
  requests one transfer at the next clean Stop. A warning alone creates
  no request. A new prompt, failure, approval edge, parked or recursive
  Stop cancels the request. It expires after five minutes. Status shows
  outstanding requests, transfer receipts and detached dispatch failures.
* The resident Stop hook consumes the request once. After allowing the
  registry to settle, the dispatcher checks the source UUID, pane, PID,
  start, worktree, workspace, idle state, Stop record, holds, leadership
  and outstanding verification. An independent check lock prevents overlap.
  The normal transfer lock and reservation protect against repeat launch.
  An uncertain launch needs reconciliation. There is no timer retry.
* The named Claude successor must have a live registration. It reads the
  brief and checks the checkout before acceptance, then runs
  `cc-codex coord review`, `cc-codex coord status` and
  `cc-codex coord takeover` without `--vacant`. Verify the leader UUID.
  Stop on failure. The project checker retires on transfer or leader
  change at its next check. Follow the project's `lead.md` after takeover.
  Confirm the old checker has retired before rebinding one authorised
  checker to the new UUID, PID and pane. Run project self-tests and confirm
  one service and process. WezTerm itself starts no project service.
* Keep the outgoing leader quiet from request through acceptance and
  thereafter. Do not send acknowledgements, checker wakes or status probes
  to it. Inspect status and the ledger read-only. A prompt blocked by
  `cc-hold.sh` still advances the idle registry timestamp. Acceptance then
  reads the source's transcript from the freeze on (`fleet/blocked.py`). It
  goes through only if blocked prompts are all there is and the last one
  explains the timestamp. A model turn, a tool call, an unknown row or a
  cut-off file refuses, as does any change in a Codex thread in T3. A native
  Codex keeps its timestamp. The receiver is shown each blocked message with
  its sender as quoted data. After a refusal leave the reservation pending,
  stop both copies and reconcile identities and activity from a separate
  authorised shell before any recovery. Never edit the recorded clock.
* Both coordinator dispatch and handover now parse the pane, UUID and
  optional name from `cc-spawn`. The name must match a specified name.
  Previously coordinator dispatch rejected a valid three-field reply.

## Codex

The installed hooks file includes PostToolUse, PostModelRequest, Stop and
compaction events. Codex shares the role policy and named transfer machinery.
Routine context pressure recommends native compaction. Automatic transfer
requires an armed warning, explicit final `FLEET_HANDOVER_READY` line,
fresh native token count at or above firm and revalidated idle ownership.
A successor also needs acceptance, a low baseline and ten minutes. A warning
inside that interval used to consume the only offer at that level. The next
eligible PostToolUse now offers once. Normal repeated prompts remain quiet.
No change to thresholds, marker requirement or native compaction policy.

## Reproduction and verification

The scratch HOME and simulated mux in `tests/self_handover.py` exercise
the real scripts with disposable PTYs. Before the fix a trap on unreserved
launch caught both plain and attended handovers, including an active check.
The old guidance advertised the legacy command. Further failing fixtures
demonstrated that a held receiver or a pane map without a registered
Claude process could accept and that the Codex offer was lost after cooldown.

The final eight cases pass. They cover idle and busy leaders, dry run,
`--keep`, explicit `--claude`, duplicate refusal, launch UUID, acceptance,
takeover, checker instructions, holds before and after request, parked and
recursive Stop, failure and prompt cancellation, and blocked source activity.
The personal login fixture established that ordinary fresh launch selected
work at 99% against a 90% warning, then checked the self-handover stayed
personal. The checker lock test used a disposable directory lock. No real
checker or client was started.

| Command | Result |
| --- | --- |
| `python3 -B tests/self_handover.py -v` | 8 passed |
| `python3 -B tests/context.py` | 12 passed |
| `python3 -B tests/handover_live_cases.py` | 28 passed |
| `python3 -B tests/receiver.py` | 19 passed |
| `python3 -B tests/coordinator_loop.py` | 13 passed, 1 requires the Codex command sandbox |
| `python3 -B tests/fleet.py` | 32 passed, 1 unrelated picker error |
| `hooks/cc-context-nag.sh --test`, `python3 -B tests/context_eval.py` | Passed |

A disposable archive of unmodified `47879b8` reproduced the two coordinator
registration failures and the picker error. Both registration tests now
pass. `Fleet.test_workspace_picker` still searches for a missing Lua source
fragment `digest.context =` in the unchanged picker. Left outside this scope.
Shell syntax, ShellCheck at error severity, Python compilation and
`git diff --check` passed. Reviewed the edits against holds, registration,
account selection, ownership, the source clock and duplicate delivery.

Desktop confirmation of actual hook timing, model follow-through, the new
pane's registration and the checker rebind remains for a separately
authorised exercise. The fixture verifies the instructions passed to the
receiver and the enforcement of ownership, not its behaviour on the desktop.

## 22 December UTC, explicit Claude launch flags

A read-only check of the then-current MeioSimEngine ledger leader
`61ab0a5c` in pane 63 found `--model claude-opus-5-6` and
`--effort medium` on the source process. The old transfer rebuilt the
account and name but omitted both flags. A disposable foreground process
reproduced the loss on immediate and deferred previews.

On Linux, the single live Claude leader to fresh Claude path now reads
the verified process's NUL-separated arguments. It recognises the
`cc-spawn` launch options, including separate and equals-form values.
It stops at a prompt, `--` or an unfamiliar option. Only validated model
and effort flags pass to the new launch. An absent flag stays absent.
No inference from status lines, model output, prompts or account defaults.
Duplicate or malformed values and the provider switch `--model codex`
stop the request. A deferred request records only the selected flags in
addition to its existing fields. Stop checks them against the live process
and dispatch rechecks before reservation. A mismatch stops the transfer.

From the source checkout with the leader idle, preview the current UUID.
Check the roster entry first. The fleet name alone may point at an older
leader.

```sh
sid=$(jq -er '.leader' docs/notes/.fleet-coordinator.json) &&
  cc-roster --row "$sid" &&
  cc-handover "$sid" --new --tab --claude --dry-run
```

For the observed launch, expect both `--effort medium` and
`--model claude-opus-5-6`. For a busy leader, only its own turn can
preview the deferred path with `cc-handover --new --tab --claude --dry-run`.
The preview creates no ticket or reservation. Leave a busy leader alone
and wait for idle to check externally.

The 22 December rerun passed 57 isolated tests. These comprised 12 in
`self_handover.py`, 28 in `handover_live_cases.py`, 12 in `context.py`
and five in `fleet.py` covering dry runs, automatic transfer, guards,
both directions and coordinator recovery. New fixtures use a compiled
dummy foreground process on a disposable PTY. They cover present, absent,
partial, duplicate, invalid and changed flags, misleading prompt text,
the personal account despite a configured fallback, both dispatch paths
and a cross-provider control. Python compilation and `git diff --check`
passed. No actual handover or live client launch was used for verification.

## 22 December UTC, pane 63 launch failure

The likely cause was a timeout locating pane 63's window before spawn.
The exact cause remains unconfirmed. For source `61ab0a5c` and transfer
`fb72f502`, the brief was written at 00:07:26.582 and the error at
00:07:32.330, about 5.75 seconds apart. The command included the expected
source pane, tab, account, model and effort. The old exception reported
exit 1 with the full command and no stderr. The requester observed no new
pane or process. The WSL tab path made a single five-second list query
before opening a gate. A timeout there reproduces exit 1 with no pane.

The WSL launcher now repeats only a failed or empty window lookup once
with a 20-second deadline before creating a gate. It discards failed output
and refuses to guess a window if the source is absent. This adds no launch
attempt. A failed named launch still leaves an uncertain reservation for
manual reconciliation. The launcher subprocess now captures stderr and
maps known failures to fixed descriptions. A typical Stop error is
`Claude handover paused. cc-spawn exit 1, anchor window lookup timed out`.
Unknown errors retain the exit code and a generic label. The diagnostic
never copies arbitrary stderr, the command, account, token or prompt.
Existing errors were left alone.

A private Linux mux with stub clients reproduced the missed lookup.
After the fix a stalled first lookup followed by success produced one
spawn with the correct UUID, model and effort. A missing source opened
nothing. A separate Stop fixture with two timeouts recorded the sanitised
error, retained the uncertain reservation and refused another handover.
An unknown launcher echoing its entire command to stderr leaked no arguments.
The WSL tab fixture also needed its existing receipt assertion updated to
read the optional third field and check the name.

55 isolated tests passed across `self_handover.py` (14), `wsl_spawn.py`
(7), `handover_live_cases.py` (28) and six focused `fleet.py` cases.
Bash syntax, ShellCheck at warning level, Python compilation and
`git diff --check` passed. The private mux cannot establish what happened
on the Windows desktop. Live reconciliation and recovery remain with the
requester. No live launch, retry, record repair or service action here.

## 22 December UTC, 00:38 Stop before reservation

The requester reported `wzcli list --format json` exit 124 before
reservation for `2d16f0d4` and handled recovery. Scope here is the failed
read before launch. Verify with a fake mux, including the final identity
check and a failed side effect. Leave live records with the requester.

Reproduced with partial stdout and exit 124. The first source check
stopped immediately, before the launcher or its separate window lookup.
The shared Python runner now retries only the exact failed command
`wzcli list --format json` once. The second child gets
`WZCLI_TIMEOUT=20` instead of the normal five seconds. The wrapper
retains its process group deadline. No timeout override leaks to later
commands. A successful list missing the source is final. Verification
reads the roster, map and source clock after the potentially slower lookup.

The Stop fixture failed the first list at initial verification, transfer
preflight, workspace validation and final locked verification. All four
recovered with a single longer read each and one simulated launch overall.
Two failed reads, a missing pane and a one-millisecond source clock change
during the final read each stopped before reservation. A failed send ran
once and left the existing uncertain reservation protection in force.

Review and verification complete. 84 isolated tests passed across
`self_handover.py` (19), `handover_live_cases.py` (28), `receiver.py` (19)
and `send.py` (18). Python compilation and `git diff --check` passed.
No live transfer, retry or fleet record repair was used.

## 22 December UTC, 03:32 no SSH session free

sshd logged `no more sessions` at both attempts of the `-7` to `-8` handover.
The mux had 64 panes and `MaxSessions` is 64. cc-spawn retried once after a
second, then reported the same `uncertain` as a launch that may have started.

A private sshd with `MaxSessions 1` and a private mux reproduced the reply. It
is one line. A refused `spawn` echoes the full argv and environment, prompt
included, before the cause. A refused `split-pane` gives only the cause. The
match therefore covers the whole line and its unescaped closing quote. A
prompt quoting the refusal cannot satisfy it. Behaviour, exit codes and record
fields are in `docs/tools.md` and `docs/codex.md`.

Two faults on the same path went with it. A deadline during the `start` write
could release the agent and still count as a failed open, so the retry could
start a second one. It now stops without retrying. wezterm's error went to
stderr whole, prompt and environment included.

`coord dispatch` of a worker also waits, holding the ledger, and still records
any failure as `uncertain`. The Windows GUI's reply was not captured byte for
byte. If its format differs the result is `uncertain`, as before.
