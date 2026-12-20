# WSL fleet checkpoint, 19 December 2026

Scope is the WezTerm checkout and the adjacent claude-config/wsl source.
Keep existing panes intact, leave hook trust and permissions alone and do not publish.
The starting changes were in cc-spawn, cc-account, wezterm.lua and WSL zshrc.

The managed Codex launcher uses --no-daemon to keep hooks tied to the owning terminal.
Native UUIDs remain unchanged. cc-roster joins validated registrations to the existing
pane map. Context comes from the last token_count and the effective window. A fresh
handover takes an explicit brief, reserves the source and requires a receiver claim.
Transfers never close Codex or cross-provider sources. See fleet/codex_fleet.py and
tests/fleet.py. Check cc-codex status before any recovery.

## Installed and verified

Installed with `./setup.sh --codex-only`. The existing links expose the changed
scripts. Codex CLI 0.179.0 help, features, local model catalogue and generated
schemas verified high, max, native fork and resume, hook events and token fields.
An isolated app server listed all ten configured command hooks with no errors
or warnings. They were untrusted. No trust, permissions or credentials changed.

`python3 tests/fleet.py` passed 28 tests, including a simulated mux, real
disposable pseudoterminals, both providers, guarded routing, notifications,
expiry, no dispatch on dry runs, stale telemetry, compaction, takeover,
restart, duplicate prevention and failed delivery. The original Claude context
tests passed. A warm restore failed once during development and passed on
repeated runs after allowing five seconds of clock skew. ShellCheck found no
errors in the modified shell scripts. Syntax checks and git diff --check passed.
Native and forced Windows-mode Lua loaded with Linux WezTerm. The host snapshot
was readable from the sandbox and reported 15 Claude sessions. No live user
pane was used as a test target.

## Coordinator and workspace selector

The local links and global guidance include the coordinator commands. See
[the workflow](coordinator.md) and [the desktop report](../.codex-picker-result.md).
The ledger is scoped to a shared checkout. Only the registered leader or its
accepted successor can direct the queue. Each dispatch reserves a unique
attempt and leaves uncertain delivery for reconciliation. Worker reports and
independent verification are separate. A fresh lead reads TEAM, running
notes, ranked plans, decisions, prior brief, live peers and worktree changes.

The isolated exercise transferred leadership from Claude to Codex and then
to a fresh Codex thread with data work still outstanding. A second test
recovered a dead coordinator by UUID. Failed worker, failed check, retry,
compaction, resume, held worker, competing leader, dry runs and duplicate
delivery guards passed. Both results were independently verified. No live
MeioSim leadership, worker state or timer changed.

LEADER+w consumes display comments from cc-roster's background digest.
Foreground interactive and exec probes have no routing authority. The Lua
fixture covered single-provider and mixed counts, topics, colours, expiry,
a stale shell and navigation. Both config modes passed Linux WezTerm's
ls-fonts check. The linked config may need a user reload. None was forced.

## Earlier activation and limits, superseded below

See [the activation guide](codex.md). The standalone ~/.zshrc could not be
written because the escalation request failed. The adjacent WSL source has
the changes. Run `wsl/install-fleet-zsh` from a normal shell and open a new
shell. The merge was tested twice on a fixture and previewed against the
installed file. Review the new hooks in /hooks before starting a new managed
Codex pane. No existing thread is registered retroactively.

The sandbox had no Windows interop socket and escalation failed. Real GUI
dispatch, desktop toast delivery and trusted end-to-end hook execution remain
unverified. Check a disposable managed tab after activation. Verify its
provider, status, tint, context and Stop notification before relying on it.
`cc-codex doctor` passed configuration and capability checks. `cc-doctor`
confirmed the links and existing Claude hook commands but failed its WSL GUI
check and Claude 2.1.353 enum extraction. Its Claude survey is behind.
Nothing was committed, pushed or published.


## Interactive tooling coordinator update

See [the current notes](notes/wezterm-coord/state.md) and
[model budgets and evaluation](context-evaluation.md). Jacob completed
shell activation, trusted hooks and native status line configuration.
The interactive lead verified the host roster, workspace, ownership and
vacancy and claimed the tooling ledger. The earlier sandbox limitation
still applies inside restricted commands. Normal host approval worked.

The registered source in the real, separately authorised project handover
was idle with a stale working edge from a blocked scheduled prompt. The
fresh receiver read and accepted the brief, claimed its own ledger and
reported its own coordinator budget. No existing pane was restarted,
closed or sent input. Trust and permission settings were left alone.
The transfer uses a workspace sandbox and the configured reviewer.

The read-only host doctor confirmed all ten hook definitions, CLI 0.179.0,
mux access and both idle and working sessions. The board and fleet JSON
agreed. The bridge checker timed out once and passed on repeat. The older
Claude enum extraction and survey remain outstanding. Neither the native
Claude nor Codex compactor was forced. The comparison uses historical
telemetry and isolated fixtures. Desktop toast delivery is still unverified.

## Coordinator loop, 19 December

The tooling ledger remains with the original registered lead. All other
projects are paused. See [the runbook](coordinator.md) and
[the current notes](notes/wezterm-coord/state.md). The opt-in foreground
watcher can continue a warm idle leader on worker events, a session restart
or an accepted change of lead. It has no authority to deploy, grant access
or choose a new scope. The watcher itself needs restarting after its shell
exits. No watcher is deployed. No live panes were exercised in this change.

Superseded later the same day: on Jacob's instruction every fleet launch of either
provider now runs on host permissions (docs/codex.md, Transfer and recovery).
A managed Codex handover or worker no longer forces an approval policy or reviewer. The existing user's settings
remain untouched. Sandbox access limits still apply. A future separately
authorised live check should confirm a rendered blank composer, one matching
native prompt and a verified response under the actual host policy.

## Workspace picker focus, 19 December

LEADER+w used to activate the pane supplying the Codex preview on every
visit. The picker now leaves tab and pane selection to WezTerm. Selecting
the current workspace also keeps the current window. The isolated picker
test reproduced the jump before the change and passed after it, including
the detached workspace fallback. Native and forced Windows configurations
loaded with Linux WezTerm. No live reload or GUI test was performed.
To confirm on the desktop, leave a workspace on a shell tab, switch away
and return with LEADER+w while the preview shows a different tab.

## Claude-style Codex UI, 19 December

The new footer is opt-in via `cc-codex ui --name repo-review`, the Windows
**Codex Fleet (Ubuntu)** menu entry or `cc-spawn --codex --fleet-ui`.
See [status lines](status-line.md) for examples and persistence. The native
thread supplies its own context and model. The local provider checks live
ownership before adding a fleet address, notes and approval state. No
changes to hook trust, user settings, installed providers or live sessions.

Managed topics now come from the latest complete native index row by UUID.
Tabs and LEADER+w consume display-only digest comments. The board,
LEADER+@ and fleet views inherit the topic from cc-peers. The fleet
address stays independent of title changes. Stop notices distinguish
a closing question mark and manual approval notices include the tool name.
Neither uses prompt or reply text as a notification body.

All 93 isolated tests passed across codex_ui (9), fleet (28), context
(10), handover (24), coordinator loop (9) and bridge (13). Also passed
the Claude context hook tests, Python and Bash syntax, ShellCheck at error
severity, git diff --check and Linux WezTerm ls-fonts in native and forced
Windows modes. The installed Codex 0.179.0 app server discovered and read
the footer with a synthetic snapshot. Its temporary home emitted helper
and bubblewrap warnings. No agent turn ran in that server. Adding and
removing the provider in a disposable home preserved the built-in footer.
Board sizes checked at 30, 50 and 108 columns.

The sandbox could not write the private cc-codex note. This checkout
holds the checkpoint. Next desktop check, when authorised, is a new
disposable named tab, its footer at two split widths, a topic rename and
a Windows notification. No GUI reload or live test was attempted.

## LEADER+w turn status, 19 December

The picker used the digest timestamp as activity for every unregistered
Codex CLI. Interactive panes without a session record now show `?` and
still count once. They no longer displace known active chats in the preview.
Registered Codex panes use the latest matching hook when it is at least as
recent as the digest row. SessionStart carries detail `start` to distinguish
it from Stop. No routing, hook trust, focus or live session changes.

All 28 isolated fleet tests passed. After the last startup and preview
adjustments, the picker, Claude status and two handover picker cases passed
again. Linux WezTerm loaded native and forced Windows configurations in a
temporary home. git diff --check passed. The desktop has not been reloaded
or tested. The remaining desktop check is to compare a managed turn and
an unregistered interactive pane in the selector when authorised.
