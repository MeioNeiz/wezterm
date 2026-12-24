# Codex in the WSL fleet

## Working in WezTerm

Run `cc-codex ui --name repo-review` from the checkout or use Ctrl+Shift+L
and **Codex Fleet (Ubuntu)**. The [fleet footer](status-line.md) adds a
coloured topic, notes, progress, branch, model, effort, context and
`@name`. The basic built-in footer remains available.

Codex's own titler names a thread once, from its first prompt, as an imperative,
so a handover or coordinator assignment was named after its boilerplate ("Accept
explicit handover brief"). The fleet titles it instead: the first UserPromptSubmit
runs `cc-codex title <uuid>` detached, which asks gpt-6-luna (about 3s, one
ephemeral exec) for a Claude-style topic from the inherited brief or the first prompt,
into `~/.codex/fleet/titles/<uuid>`. Tabs, LEADER+w, LEADER+@, `cc-peers`,
`cc-fleet`, LEADER+b and the footer show it, else the native name, else the launch
address. `/rename` still wins. A thread named before its first prompt is not titled;
`cc-codex title <uuid> --again` retitles one. Allow a digest or board refresh.
Routing still uses the address, pane or UUID. The native name may still appear in
Codex's own terminal title and `codex resume`.

Completion alerts distinguish a final question mark from an ordinary
stop. A manual approval alert includes the tool name when available.
Neither copies the reply or tool arguments into the notification.

## Activation on this machine

The linked fleet scripts, `~/.codex/AGENTS.md` and ten command hooks in
`~/.codex/hooks.json` are installed. New Codex tabs inherit
`model_reasoning_effort` from `~/.codex/config.toml` (medium on this PC).
Use `cc-spawn --codex --effort high` for a single override. The installation
leaves Codex trust, approvals, permissions, login and model settings alone.

Jacob has applied the WSL shell installer, trusted the ten hooks and installed
the native TUI status line separately. No reload is required to read live
fleet measurements. A new interactive tab can be waiting before its first
prompt. Never register one by hand.

The [WSL update timer](notes/codex-updates.md) checks hourly for stable
Codex CLI releases. New launches pick up each update. Existing sessions
keep their running version. To check it, run `codex --version` and
`systemctl --user list-timers codex-update.timer`.

Use `cc-codex status` for managed panes, exact tokens, window, sample age,
source and transfers. `cc-peers`, `cc-fleet`, the board and the tab and
workspace labels show percentages. `cc-fleet --fresh --json` adds exact
counts, sample epoch, model and source where measured. Idle means the last
measurement. Older projections may have no model.
For an older idle record, status can recover the last turn's settings from
the UUID-checked local history. These describe the last recorded request.
They cannot determine an unsent prompt's settings. A shell with a leftover
registration is inactive. Unregistered terminals are display-only hints.
When a hook record has already been cleaned up, a host check can still
distinguish a closed pane from an existing pane with an inactive registration.
The sandbox may only be able to say that the registration is unconfirmed.
Use the [board freshness checks](cc-board.md) if a worker appears missing.

Use `cc-bridge-check` and `cc-codex doctor` in normal authorised WSL for
host diagnostics. A sandbox can see a recent read-only roster without seeing
the host processes or mux. An expired snapshot establishes no vacancy.
A healthy bridge can still have a missing hook, invalid registration or
unknown context. Only successful delivery proves a hook ran.

For another WSL installation, check the distro, home, Windows installation paths,
SSH domain and port 2222 in wezterm.lua. Provision SSH independently. Install
Python 3.10+, jq, uuidgen, git, zsh, coreutils and both CLIs. Verify that
`wezterm cli list --format json` sees the desktop GUI. Run `./setup.sh` for a new
fleet or `./setup.sh --codex-only` to add Codex to an installed fleet. Only
`--sync` installs publishing and pull jobs. Existing jobs remain unchanged.

## Launch and address work

For authorised work in this project, use a visible tab or split in its
workspace. For work explicitly assigned to a different project, check
`cc-fleet --fresh --json` and preview `--workspace auto` for its checkout.
Verify the proposed workspace before launch. `--cwd` sets the directory.
`--tab --from` stays in the specified pane's window even across checkouts.
Use one worker per task and avoid concurrent edits to the same files.
On WSL, agent tabs open at the end of the window and leave your current tab
selected. A quiet notification announces the new tab. LEADER+T visits the
most recent notification.

```sh
cc-spawn --codex --tab --from "$WEZTERM_PANE" --cwd "$PWD" --name api-review -- "Review the tests"
cc-spawn --codex --workspace auto --cwd ~/work/tools --name tools-review --dry-run -- "Review the tests"
cc-spawn --codex --tab --effort max --name api-audit --dry-run -- "Check the schema"
cc-spawn --tab --name api-claude --dry-run -- "Review the API"
cc-roster --provider api-review
cc-peers
cc-fleet --fresh --json
cc-board --tsv --all
wz last api-review
```

`--account codex` and `--model codex` select the same provider. Bare `--worktree`
uses the native Codex option. Use `--cwd` for an existing worktree. Codex chooses
its own UUID. The requested name is a fleet address, independent of native titles.
Use a name, pane or UUID as a target. Ambiguous names fail. LEADER+b retains
the board layout. Unverified panes take the split path. LEADER+@ picks a name.
A Codex title in peers identifies which messaging method is available.

Claude SendMessage is Claude only. For an authorised cross-provider message use
`wz send --receipt NAME "message"`. It submits once and prints one line:
`confirmed by Codex UserPromptSubmit`, `confirmed by Claude user prompt` or
`Claude queued prompt`, or `queued in NAME's prompt queue (not yet read)`, exit 0.
`refused: ...` comes before anything is typed. `no receipt ...` exits 1 and means
look with `wz read NAME` before sending again. `--timeout S` lengthens the wait.
Plain `wz send` submits and reports weaker evidence (activity, or queue unconfirmed
for a busy receiver); `--paste` leaves a draft. A message sent from a fleet session
arrives as `[from SENDER] message`, so the receiver can tell a peer from Jacob.
To wait for a Codex worker, send, then `wz wait NAME --state finished`: it watches
the hook state with inotify and returns on that turn's Stop. `--state idle` also
counts startup. `wz last NAME` and `cc-fleet --json` carry `turn_finished` for
Codex. The tools verify the live session, pane map, foreground owner and warmth
again before submission.
They refuse unregistered numeric panes. `--force` is Jacob's override for warmth
or hold, never for identity. The installed CLI has `codex queue`, but a queue
entry does not establish delivery to the foreground TUI. Fleet Codex launches use
`--no-daemon` to keep the hook owner and terminal together.

## Following through on accepted work

Answer a standalone status check or planning request within that scope.
If Jacob directs action, start it. During active work, answer progress
questions briefly and carry on through the agreed tests and review. Stop
when asked, when the scope changes incompatibly or when a required decision,
permission, hold or ownership issue prevents further work.

For multi-step work the registered Codex worker can report one current
outcome in its own thread. Each command replaces the previous report.
These examples illustrate separate updates.

```sh
cc-codex work open "Fix the filter. Check empty results and review the diff."
cc-codex work blocked "Waiting for a decision on case sensitivity."
cc-codex work paused "Jacob paused the filter change."
cc-codex work done "Filter fixed. Both cases passed and diff reviewed."
```

`cc-codex status` shows the last reported state alongside actual turn
activity. **Idle with work open** means the turn ended without a closing
report. The Stop alert flags open work without quoting the description.
Check the private checkpoint for evidence. A report is self-assessed.
The fleet never infers agreement or completion from prompt or reply text.
An interrupt pauses open work. A new prompt leaves that pause intact.

The linked [Codex hooks](https://developers.openai.com/codex/hooks/)
supply worker guidance at startup, prompt submission and compaction
recovery. A normal warm resume recovers the same UUID's report. A changed
starting directory pauses open work. A fresh thread or fork gets the
conventions and its own record. Use project notes for shared decisions.
Recheck ownership and the latest request before acting on saved history.
This adds no timer, prompt submission, Stop decision or transfer authority.

Recording requires an active foreground owner with write access to the
fleet directory. If unavailable, keep progress in authorised project notes.
For routine context pressure, checkpoint and let native compaction keep
the work in the same thread. Only request a transfer when authorised and
the receiver has a supported way to accept. A pending source stays frozen
if acceptance fails. Never retry from another thread.

## Context and notes

The project AGENTS.md and global guidance point to CLAUDE.md, the relevant rules
and project notes. SessionStart also points at the matching Claude project memory
index when present. Use `cc-codex note "task, decisions, changes, tests, next steps"`
to replace the thread's durable note. It also reads standard input. Use `cc-note`
for ordinary fleet status, progress, log and holds where filesystem access permits.

See [context policy, configuration and evaluation](context-evaluation.md).
Completed model attempts pair with the same turn and model's measured
window. The incremental local reader also verifies the native UUID and
reads complete records only. Neither account totals nor cumulative token
counts are a context sample. An active sample expires after five minutes.
An idle reading remains visible as history. It cannot arm a transfer.
Warmth is separate. Codex uses one hour from activity without a cost estimate.

Thresholds vary by model and ledger role. The first warning asks for a
checkpoint. Higher warnings recommend native compaction for routine work.
Transfer at Stop requires a separate final line `FLEET_HANDOVER_READY`, current confirmed
native telemetry above the handover budget and a revalidated idle source.
Omit the marker to stay put. An inherited session must accept, record a
low baseline and wait at least ten minutes. Compaction clears the baseline
and active reading. A new measured window is required.

Checkpoints include the worktree, branch, changed files, original task, recent
requests and visible replies, plus the note. They refresh at prompts, stops,
interrupts, warnings and periodically on tool use. PreCompact preserves a
separate copy. PostCompact clears the budget and points back to the checkpoint.
The hook never stops native compaction. Review the working tree and verify any
unfinished command before resuming. Long text is bounded, so keep the note current.

## Transfer and recovery

```sh
cc-handover api-review --save
cc-handover api-review --new --tab --dry-run
cc-handover api-review --new --tab --claude
cc-account switch api-claude --to codex --then "Continue with the tests"
cc-handover api-review --to existing-peer --dry-run
cc-codex status
cc-restore
cc-restore resume api-review --dry-run
```

These are independent examples. Stop a source at a safe boundary before moving
it. A new session receives a path to an explicit local brief. This works in both
directions and for mixed gathers. Existing receivers must be warm and in the
same worktree. A mixed `--to` checks that the receiver is idle with an empty
prompt before it reserves anything, then submits the brief and waits for its
receipt; without a receipt the transfer is `uncertain` and needs reconciling.

Jacob wants every session on host permissions. Codex transfers and new Codex
coordinator workers use plain `cc-spawn --codex` (`--managed` is now a no-op), with
`--no-daemon` and `--yolo` from the full-access marker like any Codex launch, the
`cc-codex ui` footer launcher included. Claude transfers and workers start with
`--dangerously-skip-permissions`. Only an explicit `--ask` sandboxes or prompts,
and no fleet path passes it. Existing
sessions keep their current settings; a sandboxed one still accepts through the
claim route below. See [coordinator operation and recovery](coordinator.md).
A transfer reservation blocks scheduled Claude prompts from restarting
the source. The receiver reads the brief, checks the worktree and runs
`cc-codex accept TOKEN` if it has write access to the fleet directory
and is still in the original pane.
Keep the source inactive. A failed claim means stop and report the reason.
Only the original Claude-only flow uses ccx to close sources.

### Codex receiver with read-only fleet storage or a changed pane

A managed receiver may be able to read the brief but unable to write
`~/.codex/fleet/transfer.lock`. After checking the brief and ownership,
the named receiver can declare acceptance from its assigned directory.
Use this route for a new Codex transfer or an authorised retry of the
same pending launch. Existing peers targeted by `--to` use direct acceptance.

Use `cc-codex check-claim RECEIVER_UUID` from the host for a read-only
check of the reservation, receiver, sources, holds, worktree and mux.
Supply the current receiver's full native UUID. This check leaves the
transfer pending. The receiver must verify the work and decide to accept.

1. Run `cc-codex claim TOKEN` alone. Replace TOKEN with the transfer UUID.
   The command reads the reservation. Its output alone grants no ownership.
2. The registered receiver's existing PostToolUse hook checks the exact
   command and response, active turn, pane, UUID, worktree, holds, source
   activity and reservation. It records acceptance under the transfer lock.
3. Run `cc-codex receipt TOKEN` in a separate call. Only continue after
   it confirms acceptance for this thread across every source. If the
   hook, host mux or receipt is unavailable, stop and inspect status.

Following a GUI restart, treat stored pane numbers as historical. A warm
native resume of the same receiver UUID in the same directory can submit
a fresh claim from a changed pane. The reservation changes only when the
claim succeeds. A fork, a new agent with the same name or a reused pane
cannot take the claim. No command here wakes a session or changes its
permissions.

On DrvFS, two spellings of a directory can differ in case. The fleet
checks actual directory identity. A case-insensitive text match alone
is insufficient. If an older hook lost the pane binding in this case,
recovery requires the original launch token, a unique saved warm receiver
in the launch pane and a verified foreground process explicitly resuming
that UUID in the same directory. If evidence is missing or conflicting,
leave the source frozen and reconcile. The host repeats the checks at
claim time. The saved pane number remains historical until acceptance.

### Reconciliation

`refused` means sshd had no session free on every attempt, so no successor started.
The source stays frozen. Close panes, run `cc-codex cancel TOKEN` from a normal shell
and hand over again. A watchdog keys on `state` `refused` with `launch.started` false,
never on the error text. While cc-spawn still waits the state is `dispatching` with
`launch.waiting` true and the transfer lock is held: `coord dispatch`, `resolve`,
`takeover`, `accept` and `cancel` block, `guard`, `status` and the roster do not.
A waiting record nobody holds the lock for is a crash. Inspect it as below.

A reservation precedes dispatch. `pending` awaits a claim. `dispatching` after a
crash or `uncertain` after a delivery error requires inspection. Check the
recorded pane, brief, roster and any changes. If no receiver took ownership,
run `cc-codex cancel TOKEN` from a normal shell before retrying. Accepted
transfers cannot be cancelled. Resume the successor. No timer retries delivery.

Use `cc-spawn --codex --resume UUID` for a warm stopped thread, or `--fork UUID`
for a warm independent copy. Never pass native IDs to another provider.
`cc-restore resume NAME` returns a warm thread to its saved workspace and
worktree. Cold sessions get a fresh brief. Verify interrupted launches before
using `cc-restore resume NAME --retry`. A transfer record blocks source replay
even across restarts. Use `--run ID` for an older snapshot.

## Boundaries and checks

The integration targets WSL and the local CLI with the standard Codex home.
Shared daemon, remote, headless and nested sessions cannot reliably claim a
terminal. Isolated command sandboxes can read the recent host roster snapshot.
Desktop dispatch needs normal WSL interop and host process visibility. When
these are unavailable, use a regular WSL shell. No permission or trust bypass
is installed. Windows toast failures appear in `~/.claude/cache/notify-errors`.

From an authorised host shell run `python3 -B tests/receiver.py`,
`python3 -B tests/continuity.py`, `python3 -B tests/fleet.py`,
`python3 -B tests/handover_live_cases.py`, `python3 -B tests/context.py`,
`python3 -B tests/bridge-check.py`, `hooks/cc-context-nag.sh --test`,
`cc-codex doctor` and `cc-doctor`. The fixture suite uses a temporary home,
disposable pseudoterminals and a simulated mux. It never types into a live pane.
With Linux WezTerm installed, `python3 -B tests/wsl_spawn.py` checks tab focus
and failed moves on a private mux with stand-in commands.

## Workspace picker and leadership

Use LEADER+w for the existing workspace selector. Shifted W still creates a
workspace. The background digest detects foreground WSL Codex interactive
and exec processes, including those open before hook installation. Allow a
digest cycle, normally five seconds. No hook trust is needed for display.
Registered agents use their topic, fleet name and identity colour. Once a
session is registered, the picker can show new hook events before the next
digest. Starting Codex shows ✳ waiting. A completed turn shows ✓ for 90 seconds.

Unregistered panes use the launch name, title or directory and a process tint.
An interactive pane marked `?` counts as a chat, but its turn state is unknown.
Run `cc-codex status` to check which panes have registered. Exec shows working.
The selector counts each pane once and keeps Claude state colours. Switching
workspaces preserves the active tab and pane. The topic is a preview only.
Selecting the current workspace leaves its window focused. A shell title alone cannot
register Codex. Detached processes, inaccessible process information and
sessions without a pane identifier can be absent. Display hints expire
after 15 seconds and cannot be used for messaging, restore or transfer.

See [coordinator takeover and recovery](coordinator.md) for MeioSim, visible
mixed-provider assignments and independent result checks.


## When a coordinator looks stuck

Run `cc-codex coord status` from its checkout. Match the ledger UUID,
pane and active registration. A frozen source or unregistered tab with
a similar title cannot direct that queue. Check the last reply with
`wz last NAME` and review the ledger before considering another command.
Idle after a completed turn may mean a dependency or decision is outstanding.
A ledger records ownership and does not schedule turns.

Check the activity and transfer fields together. A frozen source can still
appear idle. A named receiver awaiting acceptance has no authority from that
transfer yet. New `--to` records say when the brief was pasted without Enter.
This describes the original delivery only. Check the receiver's current state
before acting. After acceptance check the ledger role separately. An unknown
role means the ledger needs inspection. Preserve the hold or reservation.

`cc-codex status` reports model, reasoning effort and approvals reviewer
from the thread. `auto_review` can receive a PermissionRequest event while
Codex reviews a command. In that case status says reviewing and the hook
suppresses the manual approval toast. The routing guard stays in place.
A manual or unknown reviewer still gets an alert. The native CLI controls
any actual permission dialogue. Settings in one running tab can differ
from a newly opened tab. Never infer a running tab's effort or reviewer
from the global config alone.

## When a busy native thread is absent from the fleet

Check `cc-codex status`, `cc-roster` and the [observation guide](coordinator.md).
A shared server can run hooks away from the foreground terminal. A default
launch hint alone cannot determine whether this happened. A first prompt,
a matching project name or a fresh transcript is insufficient to bind a
pane. `cc-codex observe UUID --follow` reads changes without sending input.
For future authorised launches use a visible tab with
`cc-spawn --codex --tab` and the normal workspace and naming
arguments. Preserve the existing session. Never create a synthetic record
or start another copy of the same work to make it visible.
