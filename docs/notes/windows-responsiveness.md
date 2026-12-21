# Windows WezTerm responsiveness, 19 December 2026

## Windows evidence

Windows Application Hang events (1002) name wezterm-gui.exe at 02:48:01,
03:18:33 and 03:23:20 UTC. Windows Error Reporting (1001) recorded
AppHangB1. The GUI log for process 26408 stopped at 03:22:48. These event
times are when Windows recorded the closures. They do not identify the cause.

In Windows PowerShell, run the following from this checkout.

```powershell
.\tests\windows_responsiveness.ps1 -Seconds 30
Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1002} |
    Where-Object { $_.Message -like '*wezterm-gui.exe*' } |
    Select-Object -First 5 TimeCreated, Id, ProviderName
```

The probe sends WM_NULL to the main window with a 250 ms deadline, then
waits 65 ms between attempts. It stops on a process or window change.
It never types, scrolls or changes focus. This tests whether Windows can
get a response from the GUI. It cannot measure input to display latency.

| UTC start | Attempts | Over 50 ms | No reply by deadline |
| --- | ---: | ---: | ---: |
| 03:22:02.63 | 237 | 44 | 22 |
| 03:22:51.18 | 88 | 87 | 87 |

Both samples used PID 26408 during fleet restoration and activity. The
first ran for 30 seconds. In the second, 87 consecutive calls took roughly
250 to 272 ms each without a reply. The last of those started at 03:23:20.39.
One call returned during closure, then the probe detected a window change
and stopped early. The 87 failures span about 29 seconds. The gap between
runs is unsampled. A count of missed probes is not a percentage of time
frozen. Slow replies also reduce the number of attempts.

Between 03:22:09 and 03:22:39 a separate PowerShell process read the WSL
share-snap file every 500 ms using IO.File.ReadAllBytes. Across 59 reads,
median 8.08 ms, p95 12.02 ms, maximum 16.29 ms. The GUI logged a 208 ms
glob of the Claude sessions directory at 03:22:36.89. The 120 second
workspace save can access this directory. The warning occurred outside
the probe runs. Neither the individual listing nor the snapshot readings
explain a 29 second stall. Check the GUI thread during a hang before
attributing this to WSL, saving, rendering or any particular agent.

No changes to the live configuration, shell settings or agent inputs.

## Independent checks after restoration

In the next GUI process (29988), the main window thread used 16.61 CPU
seconds in 17.81 seconds of wall time, about 93% of one logical core.
GetWindowThreadProcessId identified the thread. I sampled its Windows
TotalProcessorTime and ThreadState 68 times from 03:27:08.68 to 03:27:26.49.
65 samples reported Running. The GUI logged a 489 ms sessions glob during
this interval. This is a different process and time from the missed probes.
It points to substantial work on the GUI thread. We have no stack trace
identifying which code consumed that time.

I reviewed and reran the [typing](windows-typing.md) and
[scrolling](windows-scroll.md) agents' fixtures. The typing rerun covered
630 letters. Median local echo was 6.52 ms for installed zsh, 0.12 ms
minimal, 2.11 ms without mounted paths and 2.36 ms for Codex at 25 ms
spacing. I also applied wsl/install-fleet-zsh --speed to a temporary home
with copies of the installed files. Five alternating pairs of 14 keys gave
6.10 ms median installed and 3.19 ms tuned. That benefit is for commands
at the shell prompt. A running Codex composer handles its own keystrokes.

All four mouse binding combinations and eight autoscroll simulations passed.
I replayed the same extracted Lua block with the Windows wezterm.exe
show-keys command and a disposable config. It agreed with Linux WezTerm.
The 1.50 second delay at minimum speed on a mouse-capturing alternate
screen is specific to middle-click autoscroll. Its timer can also keep
sending input when the screen changes inside the same pane.

Run the extra offline test with `python3 -B tests/windows_codex_scroll.py`.
It creates a synthetic 300-paragraph conversation in a fresh temporary home
and uses the local Codex CLI with no credentials or submitted turn.
The default view requested alternate screen and SGR mouse reporting.
The inline --no-alt-screen view requested neither at startup.

Two runs sent 40 individual upward SGR reports to the default view, each
followed by an 80 ms pause after the first completed synchronised redraw.
The earliest numbered text moved from 288 to 270 in both runs. Median
time to the first redraw terminator was 1.86 and 1.85 ms, p95 2.19 and
2.30 ms. A redraw can reveal blank space. Movement is checked across the
run. This measures local PTY output, excluding physical wheel input, SSH,
Windows paint and display time. No active generation or live Claude
conversation was tested.

## Priorities

1. Investigate Windows GUI stalls first. Compare a disposable minimal
   configuration and a copy with the fleet callbacks, using identical
   synthetic output. Profile the GUI thread through a save interval and
   compare frame and input timings. No production reload for this test.
2. Treat shell lookup and the autoscroll timer as separate, smaller issues.
   Test immediate first movement and cancellation on a screen change.
3. For a native app prototype, keep the composer, scroll position and
   cached transcript local to the desktop. Let a separate process in WSL
   or on macOS own agent lifetimes and stream changes. Test that typing
   and scrolling still work during a 30 second disconnect and that opening
   the UI again reconnects without repeating work. Keep the named agents,
   project groupings, approvals, handovers and keyboard navigation.

## Recurrence during restoration, 03:27 to 03:28 GMT

PID 29988 briefly responded at 03:27:41, then a pane list timed out
according to the incident report. Jacob saw the UI freeze again. The same
GUI logged activity through 03:30. There is no sign of a process restart
between these two freezes. The CLI timeout alone cannot time the freeze.

I compared the Windows GUI and CLI logs in .local/share/wezterm with the
existing thread sample, WSL notify-log, restore snapshots and the
[restore reconciliation](restore-2026-12-19.md). Times are UTC on 19 December.

| Time | Evidence |
| --- | --- |
| 03:23:21.691 | GUI 29988 started logging after the 03:23:20 AppHang. |
| 03:23:23.663 | Resurrect reported a missing active_tab restoring wezterm. The GUI continued. |
| 03:25 to 03:29 | session-crash-and-restore reported ten restores followed by six more, four retried once. |
| 03:25:40 to 03:26:20 | Launch notices for typing, this thread and scrolling in panes 25, 28 and 29. |
| 03:27:08.682 to 03:27:24.109 | Main window thread 7676 used 14.53 CPU seconds in 15.43 seconds, 94% of one logical core, before the directory scan below. |
| 03:27:24.610 | GUI logged a 489 ms glob of ~/.claude/sessions/*.json, 502 ms of share time that second. |
| 03:27:26.494 | The thread sample ended. No CPU sample covers the second freeze. |
| 03:27:40.575 to 03:27:41.275 | CLI logs 5644 and 6916 reported closed pipes. GUI logged six connection resets. Pane 31's launch notice arrived at 03:27:41. |
| 03:27:43.280 to 03:27:43.285 | PID 32716 logged this team's isolated show-keys Lua replay. Separate process, disposable config, no live mux commands. |
| 03:27:45 to 03:28:33 | GUI logged six more connection resets. A separate worker also recorded a host mux timeout at 03:28. |
| 03:28:50.332 to 03:28:50.376 | CLI logs 30912 and 31728 reported closed pipes, then GUI logged four resets. |
| 03:28:55 to 03:29:04 | Launch notices resumed for panes 32 to 34. |
| 03:29:25.861 | Another sessions glob took 316 ms. Run 1797650603 saved 16 rows at 03:29:26. |

The 121.25 second gap between the glob warnings fits the 120 second save
timer, which rearms after completion. A save can request a missing session
directory through digest.claude_cwd and digest.session_cwd. The logs do
not identify the caller. The reset clusters are consistent with clients
disconnecting while the GUI was busy. They do not establish causation
or map a particular request to a given retry.

The older GUI 8956 logged a 134,164 ms actions.d listing at 02:46:59.280.
The share budget only charges a read on return, so it cannot bound one
blocking read. This is a real risk. The current trace also shows sustained
GUI CPU use before the 489 ms scan. The earlier stall cannot be assumed to
explain either later freeze. Compare GUI thread CPU and stack samples with
save and tab activity if stalls recur after the share fix.

This team's changes were tests and notes only. The shell timing rerun
finished at 03:27:23.54. Further disposable PTY tests started at 03:27:58.
They added local work. The WM_NULL test ended with the previous GUI at
03:23:20. No runtime config edits or reloads by this team. At inspection
the last edits to wezterm.lua and bin/cc-spawn were at 03:08, wsl/wezterm
at 02:56 and bin/cc-share-snap at 02:16. The currently loaded configuration
could still contribute. I shared the timeline with session-crash-and-restore,
who owns the Windows share and snapshot changes. No CLI polling or restart
during this investigation.

### What the restore clients saw

The successful list at 03:27:40 was already slow. Pane 31 opened a second
later. **The next two restores failed before creating a tab.** The reported
freeze overlaps the wait for the GUI to identify existing windows.
The trace cannot tell whether pane 31,
the existing tabs or other GUI work triggered it.

| GMT on 19 December | Saved evidence from the recovery sessions |
| --- | --- |
| 03:27:24 to 03:27:40.584 | The recovery command containing the JSON list took 16.16 s including local checks. It returned panes 20 to 30. |
| 03:27:41 | The launch log records pane 31 in wezterm. |
| 03:27:44 to 03:28:33 | Process samples show the WoW receiver lookup first, then the rotation worker lookup. Both reported an unknown window and opened nothing. The restore batch returned at 03:28:33.279. |
| 03:28:47 | Two list clients were still running. WSL PIDs 2736351 and 2736461 had elapsed times of eight and seven seconds. |
| 03:28:50 to 03:28:51 | The JSON command returned panes 20 to 31 at 03:28:50.339 after 10.85 s including local checks. The other session recorded 9.933 s for a plain list. Both produced output despite the closed pipes logged in the same interval. |
| 03:28:54 to 03:29:04 | The other session recorded 0.45, 0.43 and 0.51 s for successive lists. The launch log records pane 32 at 03:28:55, then 33 and 34 at 03:28:59 and 03:29:04. |
| 03:29:09 to 03:29:31 | A list with an 18 s deadline timed out at 03:29:28. Pane 35 opened at 03:29:31. |
| 03:29:58 to 03:31:28 | The 90 s list timed out. The GUI had supplied the workspace mapping for all 16 recovered threads in the 03:31:26 save of run 1797650603. A pending CLI request alone cannot establish 90 s of continuous GUI unresponsiveness. |

In the version of [cc-spawn](../../bin/cc-spawn) used here, an empty
workspace listing triggers one more request with a 20 s deadline. With
the normal 5 s first deadline and the 3 s spacing in
[cc-restore](../../bin/cc-restore), two failed lookups can account for
about 53 s between the first attempt and the second failure. The exact
request durations are unknown. Neither failed attempt reached the code
that creates a temporary window, moves the tab and starts the agent.
There were 74 seconds between the launch notices for panes 31 and 32.

These timings come from existing command records, process samples,
`~/.claude/cache/notify-log` and the saved roster. The two recovery
sessions had overlapping requests. The timestamps do not map Windows
pipe errors to individual WSL clients. This recovery thread changed
notes only and did no runtime edits or reloads. For the next isolated
test, compare a single lookup with concurrent lookups across a save,
recording GUI thread stacks and window response separately from CLI
completion.

## 03:37 edit boundaries

Jacob assigned the recurring GUI stalls to codex-da3395. I am taking the
tab and status rendering path and isolated regression checks. Preserving
session-crash-and-restore's Windows share layer, action queue and snapshot
edits. The peer's earlier ownership message stands. The new coordination
send timed out checking the mux, so I am using this note and avoiding retries.

## Targeted fix and desktop status at 03:44 GMT

The checkout contains a fix for three repeatable sources of GUI work.
Desktop recovery is unconfirmed. The installed WEZTERM_CONFIG_FILE points
to this checkout, but PID 29988 has logged no new configuration load.

- The Windows save path used to glob the Claude session registry and open
  each file to find a working directory. The GUI logged 12,991 ms for the
  glob at 03:37:47 and 35,333 ms at 03:41:05. Both operations began before
  the new Lua was installed at 03:41:01. Timings include any work done while
  the call was pending. They cannot distinguish I/O from GUI scheduling.
  The roster already reads these directories. It now includes Claude's
  working directory in the existing digest. The GUI verifies the session
  map before using it. An old digest or reused pane falls back to the shell
  or workspace directory. The separate restore-time cold check is unchanged.
- Title changes could overlap while a status handler yielded. The Windows
  handler now admits one update per window at a time and releases its guard
  on errors. The next tick still updates the window. The fixture forced 80
  callbacks to overlap. Before the change all 80 computed and rendered a
  status. After it one did. Another window could still update independently.
- Each fancy tab used to scan every title for common words. A Windows window
  now shares that result for the current second, invalidated on a tab count
  change. With 24 tabs and 60 synthetic heartbeats, the number of pane label
  reads in this step fell from 34,560 to 1,440. Per-tab topic changes still
  invalidate the individual title. Common words may lag by a heartbeat.

The active snapshot writer picked up the new digest. At 03:41 the snapshot
contained two Claude folder entries and 15 Codex entries. Both Claude IDs
matched the session map. The writer and Windows share wrappers remain with
session-crash-and-restore. The existing timer skips action-directory scans
on stale or legacy snapshots. Updated the stale test expectation and checked
that a direct poke still probes in both cases.

### Verification

All 57 cases passed across the following suites. The last command runs the
three rendering cases again with Windows WezTerm using a scratch config.
The simulated callback counts are work measurements, not frame timings.

```sh
python3 -B tests/fleet.py
python3 -B tests/handover_live_cases.py
python3 -B tests/wsl_speed.py
python3 -B tests/windows_render.py
WEZ_TEST_WINDOWS=1 python3 -B tests/windows_render.py
```

Bash syntax, ShellCheck at error severity and git diff --check passed.
Linux WezTerm loaded native and forced-Windows configurations. Windows
ls-fonts loaded a copy of the full configuration and exited successfully.
Both the baseline and modified full config printed three identical Windows
command syntax warnings. The isolated Windows callback tests ran cleanly.

### Live limit

At 03:37:39 and 03:42:13 the same GUI missed 30 of 30 WM_NULL deadlines
in each ten-second sample. The main window thread used about 94% of one
logical core in both intervals. Claude was registered busy in the first
sample. The second sample showed 8.28 seconds of user CPU in 9.85 seconds
of wall time. No active output was injected. The installed CLI has no
configuration reload action. No keyboard shortcut was injected and no
sessions were restarted, closed or restored.

When the window responds, reload with Ctrl+Shift+R once. Confirm a fresh
configuration load in the GUI log, then repeat the bounded response and
thread checks through a save while Claude is producing output. If the
GUI still stalls, collect a GUI thread profile before changing more settings.

A concurrent edit at 03:43:55 reduced window and process lookups during
save. I preserved it and rechecked full config loads, rendering and WSL
speed. The additional tests/windows_save.py passed on Linux and Windows
with one window scan, nine workspace lookups and two process probes.
That brings the total to 58 distinct passing cases. The running GUI has
yet to demonstrate a save with the combined fixes.

## 03:53 GMT, title traffic and CPU

Jacob's independent Windows sample found 39 GUI thread CPU seconds in 41
seconds of missed WM_NULL replies starting at 03:39:17, before the next
save. At 03:39:42 a separate show-keys process took 2 ms each time across
three globs of the same 57 files. A slow return from a yielding glob can
include time waiting for the GUI thread. The earlier 134 second actions.d
read remains a separate reason to keep the share off the hot path.

The installed WSL launchers now reduce title changes at source.

- cc-codex run and ui keep the thread and project in the terminal title,
  omitting the animated activity field when a WezTerm pane and Windows
  bridge are present. A later explicit CLI setting can override this.
- cc-spawn writes the named Claude pane title once and suppresses Claude's
  own title changes. Activity still comes from the registry and hooks.
  A warm Claude resume can use its saved statusLine session name without
  passing --name. With no usable name, the launcher keeps native titles.
  A static pane title will not follow an in-session rename.
- Existing agents keep their original launch options. No sessions were
  stopped, resumed or sent input. Direct invocations outside these launchers
  keep their existing behaviour.
- The Windows status callback checks focus, skips repeated background
  mode queries for the same pane in the same second and avoids sending
  unchanged status text more than once a second. Changed foreground modes
  still update immediately. The 2 s status timer still gets rearmed.
  The live event handler logs `Windows status coalescing active` once on
  startup so a CLI config load cannot be mistaken for GUI activation.

### Isolated regression evidence

| Check | Baseline | Updated |
| --- | ---: | ---: |
| Codex terminal title writes in three seconds of work | 32 | 1 |
| Claude's own title writes in five seconds from startup | 8 | 0 |
| Leader queries in 300 unfocused status calls | 300 | 1 |
| Status writes in the same burst | 300 | 1 |

Both clients ran in disposable homes against a pending loopback request.
Codex still emitted working state and Claude displayed its interrupt hint.
The Claude count excludes the one title set by cc-spawn. A private mux
checked that title, the disable flag, warm resume, malformed title fallback,
tab selection and failure cleanup with stand-ins. The callback counts use
the extracted Lua in Windows and Linux WezTerm. They measure work saved
inside the handlers, excluding native tab bar construction and painting.

All 73 cases passed in fleet, handover_live_cases, codex_ui, wsl_spawn,
wsl_speed, windows_titles, windows_render and windows_save. Render and
save passed a second time with WEZ_TEST_WINDOWS=1. Full configuration
loads, Bash syntax, ShellCheck error checks and git diff --check passed.
The three pre-existing Windows command warnings remain.

### Live activation and limits

The Windows user WEZTERM_CONFIG_FILE resolves to the edited checkout. Windows
read the new marker and updated the file timestamp at 03:50:29. PID 29988
showed no reload. Its log still showed direct Claude registry reads at
03:51:35 and 03:53:35. The snapshot writer advanced from tick 996 to 1066
and included @poll. That establishes writer activity only.

PID 29988 replied to 120/120 probes starting at 03:50:29. From 03:53:06 to
03:53:48 it replied to 494/494 across the scheduled save at 03:53:35. The
median was 0.096 ms, p95 23.363 ms and maximum 44.011 ms. GUI thread 7676
used 10.016 CPU seconds in 41.813 s. The digest showed one busy Codex and
no busy Claude throughout. The GUI had recovered under lighter load before
the new handler ran. These replies do not establish that the patch fixed
the incident.

Jacob was asked for one Ctrl+Shift+R. After the marker appears in the
log of the running GUI, sample WM_NULL and GUI thread CPU across a normal
save with active output. Record which agents started with the new options.
Avoid synthetic input, CLI polling, restarts and restore bursts.
