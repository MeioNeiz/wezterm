# Sessions that survive the WezTerm GUI dying: research, 2026-12-11

Scope: ~40 Claude Code sessions in ~110 wezterm panes, ~50 workspaces, macOS nightly
20260803-054620-6f8b1d41, plus the same wezterm.lua on Windows with panes in WSL.

Evidence key: **[src]** is wezterm `main` at commit `0182152` (10 Dec 2026), cloned to
`scratchpad/src/wezterm`. Links use
`https://github.com/wezterm/wezterm/blob/01821526971234923bc13a67bb3296556b56260f/<path>#L<n>`,
shortened below to `<path>:<line>`. **[doc]** is the docs in that tree (the source for
wezterm.org). **[issue]/[PR]** is github.com/wezterm/wezterm. **Inferred** marks my own
reading, not something a source says.

## 0. Headline

1. **A unix-domain mux server does keep panes alive when the GUI dies.**
   `wezterm-mux-server --daemonize` forks and calls `setsid`, so it is its own process
   reparented to launchd. A client that disconnects does not kill panes. Reconnecting
   rebuilds every window, tab and workspace. Pane ids inside the server (`WEZTERM_PANE`,
   `wezterm cli` with the pane's `WEZTERM_UNIX_SOCKET`) stay the same. **The GUI's Lua
   ids do not.** The GUI makes a new local id for every remote pane, and the Lua API has
   no way to get the remote one (wez in #4187).
2. **Several things the fleet relies on stop working in client panes.**
   - `pane:inject_output`: does nothing.
   - `get_foreground_process_name` / `get_foreground_process_info`: return nil.
   - `get_lines_as_text`: returns blank lines for rows it has not fetched yet.
   - User vars: empty after a reconnect.
   - `gui-startup`: does not fire.
   - resurrect: saves no pane text and no process for remote panes.
3. **Known risks of the mux server, open in 2026:**
   - #8298: every client, including each short-lived `wezterm cli`, gets render pushes
     for every pane.
   - #7692: the server can stay alive but stop answering under load.
   - #8217: on macOS, a GUI attached to a unix-domain mux froze, and relaunched GUIs
     stayed blank.
   - #8086: a tab-bar rebuild storm in mux clients.
   - The resize hang (section 4) can now hang the server, and the server holds every
     pane.
   - GUI and server must have the same codec version, so some nightly upgrades mean
     restarting the server, which kills every pane.
4. **Windows.** WSL panes today are `wsl.exe` children of `wezterm-gui.exe` under ConPTY,
   so they die with the GUI. `wezterm-mux-server.exe` also registers the WSL domains, so
   a Windows-side unix domain with `default_mux_server_domain = "WSL:Ubuntu"` should keep
   WSL panes alive (inferred, untested). The documented route into a mux server *inside*
   WSL2 does not work (no AF_UNIX interop; the `proxy_command` workaround hangs, #7959).
5. **The narrow-pane hang is not fixed upstream.** `adjust_x_size` / `adjust_y_size` at
   HEAD still have the infinite loop. Three fix PRs are open (#8030, #8133, #8412) and
   two issues (#7765, #8292 follow-up). Under a mux the same loop runs in the server too.
6. **Possibly relevant to today's memory deaths (inferred):** open PR #8209 says every
   `wezterm cli` connection leaves its channel alive "while no mux notification occurs".
   This is the same `wezterm-mux-server-impl` code the GUI uses to serve its own
   `gui-sock`. A heaptrack capture in #7363 found 7.34 GB retained by a poller calling
   `wezterm cli` every 1-2 s. Busy Claude panes produce notifications, which prune these
   channels, so the effect may be small here. Worth measuring before re-architecting.

---

## 1. unix_domains + wezterm-mux-server on macOS

### 1.1 Does a GUI crash or quit leave the server and panes running?

Yes, by design.

- **The server detaches itself.** `wezterm-mux-server/src/daemonize.rs:84-93` forks, then
  `setsid()?;`. The re-exec'd server strips `WEZTERM_PANE` and `WEZTERM_UNIX_SOCKET` from
  its own environment (`wezterm-mux-server/src/main.rs:193-201`).
- **The GUI starts it on demand.** The default `serve_command` is the sibling binary
  `wezterm-mux-server --daemonize` (`config/src/unix.rs:116-128`). The GUI runs it only if
  the first connect fails and auto-start is allowed (`wezterm-client/src/client.rs:742-750`).
- **A client disconnecting is not a kill.** The server's per-connection loop returns
  quietly on EOF or broken pipe ("Client disconnected: no need to make a noise",
  `wezterm-mux-server-impl/src/dispatch.rs:73-79`). Nothing there touches panes.
- **Closing a window detaches.** `ClientPane::ignore_next_kill` says closing a window
  "effectively 'detaches' the window so that reconnecting later will resume from where
  they left off. It isn't perfect." (`wezterm-client/src/pane/clientpane.rs:246-256`).
  Changelog 20230408: "closing a window that has any mux client panes will now detach the
  associated domain(s)" (`docs/changelog.md:911`).
  - Closing a *tab or pane* in the GUI does kill the remote pane:
    `can_close_without_prompting` returns false for Tab and Pane
    (`clientpane.rs:603-609`).
- **The GUI reconnects by itself.** On a transport error that is not EOF it loops with
  backoff and `ClientDomain::reattach` (`client.rs:1060-1100`). On a plain EOF it does
  not ("Don't reconnect for a simple EOF").
- **Users report it working.** #8086 (macOS, 2026-08): "Quitting and relaunching the GUI
  fixes it instantly (the mux sessions survive)". #8217: a unix-domain mux held "22 panes
  across 3 windows" through several GUI relaunches. #7861 shows the reverse: when the
  server crashes, "All 28 panes lost simultaneously since they all live in the single
  mux-server process".
- **Not verified:** a SIGKILL of the GUI is EOF to the server and needs nothing from the
  GUI. I did not run this test (read-only brief).

**Startup arguments.** Docs (`docs/multiplexing.md`, wezterm.org/multiplexing.html) give
`config.unix_domains = {{name='unix'}}` plus
`config.default_gui_startup_args = {'connect','unix'}`. They say `connect_automatically`
is older and "`default_gui_startup_args` is recommended instead as it works more
reliably". Caveats:

- `default_gui_startup_args` is ignored when the launcher passes its own args. Linux
  desktop launchers did this in #6947. Inferred: launching `WezTerm.app` from the Dock
  is fine.
- #6674: `gui-startup` window tweaks (maximise) do not happen under `connect unix`,
  because that event does not fire (1.5).

### 1.2 Pane ids after reconnect

- **Server ids are stable.** The server allocates them, and they live as long as the
  server process. Spawned children get `WEZTERM_PANE=<server id>` and inherit the
  server's `WEZTERM_UNIX_SOCKET`, which the server sets to its listening socket
  (`wezterm-mux-server/src/main.rs:314`, `mux/src/domain.rs:479-482`).
- **GUI ids are new on every attach.** Each `ClientPane::new` calls
  `alloc_pane_id()` for a `local_pane_id` (`clientpane.rs:55-63`).
  `Pane::pane_id()` returns the local one (`clientpane.rs:260-262`).
  `process_pane_list` makes a new `ClientPane` for every remote pane it has no mapping
  for (`wezterm-client/src/domain.rs:579-620`).
- **The maintainer says so.** #4187 ("active_pane.pane_id returns a different value to
  WEZTERM_PANE", closed): "The value reported by the GUI and the lua object model is the
  local pane id within its built-in mux instance ... The namespaces are different ... What
  you see in the `WEZTERM_PANE` env var is the pane id within its owning multiplexer
  domain ... that pair of env vars identifies the pane ... there is no API for returning
  the remote pane id".
- **Lua cannot translate.** `wezterm.mux.get_pane(id)` resolves the GUI's local id
  (`lua-api-crates/mux/src/lib.rs:86-92`). There is no remote-id method.
  - `pane:get_domain_name()` gives only `"unix"`.
  - `get_metadata()` on a ClientPane gives only `is_tardy` / `since_last_response_ms`
    (`clientpane.rs:264-280`).
- **Fleet impact (inferred):**
  - Hooks and scripts keyed on `WEZTERM_PANE`, talking to the server through the pane's
    socket, keep working and stay valid across GUI restarts.
  - Every wezterm.lua path that compares `pane:pane_id()` with a stored `WEZTERM_PANE`
    breaks. There are 28 `pane_id()` uses, e.g. `read_session_id(pane:pane_id())` at
    wezterm.lua:400 and `/tmp/nvim-wez-<id>.sock` at :1090.
  - Possible bridges, all fragile:
    - The hook sets a user var carrying `WEZTERM_PANE`. It is lost on reconnect (1.4)
      and must be re-sent.
    - Lua runs `wezterm cli list` against the server and matches panes on
      (workspace, window order, tab order, left_col, top_row). `cli list` has those
      fields (`wezterm/src/cli/list.rs:119-142`).

### 1.3 Workspaces across reconnect

- **Preserved.** The server stores a workspace per window. `ListPanes` entries carry it,
  and the client makes local windows with `mux.new_empty_window(workspace.take(), ...)`
  (`wezterm-client/src/domain.rs:579-581, 660-666`).
- **Changes propagate.**
  - Workspace changes and renames from the GUI go to the server
    (`domain.rs:282-330`, `update_remote_workspace`).
  - Server-side changes go to clients (`dispatch.rs:156-171`
    `WindowWorkspaceChanged`, `:188-199` `RenameWorkspace`).
- **The active workspace is not synced.** The server ignores
  `ActiveWorkspaceChanged` (`dispatch.rs:205`). Inferred: a fresh GUI opens on its
  default workspace, not the last one shown. The fleet's `last_workspace` file (wezterm.lua
  ~584/804) would still be needed.

### 1.4 Feature by feature, client (mux) pane vs local pane

| feature | in a unix-domain client pane | evidence |
|---|---|---|
| `wezterm cli` from inside a pane | talks to the **server**, server ids, full fidelity; works with the GUI dead | env as in 1.2; `client.rs:1223-1255` uses `$WEZTERM_UNIX_SOCKET` first |
| `wezterm cli` from wezterm.lua child processes | talks to the **GUI's** built-in mux (`gui-sock-<pid>`), GUI ids, ClientPane data | GUI sets its own `WEZTERM_UNIX_SOCKET=.../gui-sock-<pid>` (`wezterm-gui/src/main.rs:413-415`); children of `run_child_process` inherit it (inferred) |
| `wezterm cli` from launchd/cron (no env) | GUI first if one is running, else first unix domain; `--prefer-mux` skips the GUI | `client.rs:1229-1253`; docs `cli/cli/index.markdown` |
| `wezterm cli get-text` against the server | full scrollback (server LocalPane) | inferred from code path |
| `pane:get_lines_as_text` in GUI Lua | rows not cached come back **blank**, and a fetch is queued (rate-limited by `ratelimit_mux_line_prefetches_per_second`) | `wezterm-client/src/pane/renderable.rs:757-761`; `clientpane.rs:73-74` |
| `pane:inject_output` | **no-op** | ClientPane has no `perform_actions`; trait default is `{}` (`mux/src/pane.rs:260`); doc: "works for local panes but not for multiplexer panes" (`docs/config/lua/pane/inject_output.md`); #7842 |
| `get_foreground_process_name/info` | **nil** | trait defaults return None (`mux/src/pane.rs:331-339`), ClientPane doesn't override; doc: "Multiplexer panes do not report this information"; #6027 closed "Working as documented" |
| `pane:get_tty_name` | nil | default `tty_name` None (`mux/src/pane.rs:341-343`) |
| `get_current_working_dir` | works, from OSC 7 synced by the server | `clientpane.rs:555-557`; server sends `working_dir` in render changes (`sessionhandler.rs:42`) |
| `pane:send_text` / paste | works (written to the server) | `PaneWriter` (`clientpane.rs:640-655`) |
| user vars (OSC 1337 SetUserVar) | updated live via `NotifyAlert`; **start empty on every attach**, not resent | `clientpane.rs:188-190`, field init `:133`; no user_vars in server impl or codec (grep); #5832 open since 2024-07 |
| `user-var-changed` event | GUI emits it on the forwarded Alert (`wezterm-gui/src/termwindow/mod.rs:1935`) | same on-screen-only limit as local (repo `dead-ends.md`, not re-measured) |
| bell / toast / progress alerts | forwarded per pane to every client | `dispatch.rs:121-128`, `sessionhandler.rs:182-205`; macOS toasts are already invisible (dead-ends.md) |
| has_unseen_output, progress | supported | `clientpane.rs:191-203` |
| kitty/iTerm2 images | work but costly: #7527 (OOM and stack overflow in the PDU path, kitty images named), #5892 glitches | issues |
| semantic zones | broken through non-local domains | #5141 open |
| focus events | none when connected to a mux server | #6719 open |
| kitty keyboard state | not propagated | #7097 open |
| alt-screen state | fixed in nightly (server now tells the client) | changelog nightly, #4922 |
| `gui-startup` | **does not fire** for `wezterm connect` | doc `gui-events/gui-startup.md`: "This event does not fire for `wezterm connect` invocations"; source `wezterm-gui/src/main.rs:455` `if !opts.attach` |
| `gui-attached` | fires after attach | `main.rs:384`; doc `gui-attached.md` |
| `mux-startup` | runs **in the server**, once, before the default program | `wezterm-mux-server/src/main.rs:257`; doc `mux-events/mux-startup.md` |
| window events (`update-right-status`, `format-tab-title`, key bindings) | still in the GUI, but on ClientPanes, so with the limits above | inferred |
| resurrect.wezterm | README: `"process"` "value is empty if attached to a remote domain", `"text"` "not saved if attached to a remote domain, see issue 41"; #41 open since 2024-08 | github.com/MLFlexer/resurrect.wezterm README |

**Docs and source disagree on `wezterm cli` targeting.**

- The docs list `--prefer-mux` as the first rule, then `$WEZTERM_UNIX_SOCKET`
  (`docs/cli/cli/index.markdown`).
- The source checks `WEZTERM_UNIX_SOCKET` first. `--prefer-mux` only skips GUI discovery
  when that variable is unset (`client.rs:1226-1240`).
- So `--prefer-mux` does nothing for a process whose env names `gui-sock`. To reach the
  server from GUI-launched scripts, unset or override the variable.

**Lua in the server.** The server loads the same wezterm.lua and runs `mux-startup`
there. Inferred:

- That is the place to restore after a *server* death (not a GUI death).
- In the server, panes are LocalPanes, so `inject_output` and the process APIs work.
- `gui_window()` is nil there, so the resize parts of resurrect's
  `restore_workspace` cannot run.

### 1.5 Known problems, 2024-2026 (all open unless noted)

**Fan-out, load and hangs**

- **#8298** (2026-11): every connection, including each short-lived `wezterm cli`,
  subscribes to all notifications. `PaneOutput` schedules a render push for every pane
  to every client: "main-thread work ≈ (#connected clients) × (rate of output across all
  panes)". Confirmed at HEAD: `dispatch.rs:64,111-113`, `sessionhandler.rs:241-252`.
  The GUI's own `gui-sock` uses the same code, so this cost exists today. A mux setup
  moves it into the process that owns every pane.
- **#7692**: the server stays alive but stops answering `wezterm cli` under load. A 2026
  comment reproduces it with 3 Claude Code and 2 Codex TUIs on a nightly.
- **#8217** (macOS, 2026-09): a GUI attached to a unix-domain mux froze. Relaunched GUIs
  stayed blank while `wezterm cli --prefer-mux` still worked. It cleared after raising
  `net.local.stream.sendspace/recvspace` from 8192 to 262144. Cause unknown.
- **#8086** (macOS, 2026-08): a mux client rebuilds the tab bar ~187×/s. Each rebuild
  marshals every tab and pane into Lua twice per tab. A comment confirms the same
  amplification with a local GUI. Fix PR #8131 is open. Relevant here: this config has a
  heavy `format-tab-title`.

**Resizing**

- **#5142** (2024): resize feedback loop in mux domains, panes "dance". Fix PR #6062 is
  still open.
- **#7331**: sluggish resize.
- **#8358** (2026-11): two clients on one mux resize each other's panes.
- **#8292** (2026-10): unzoom after an outside zoom gives a wrong layout. The follow-up
  comment reports a GUI hang when shrinking.

**Focus and freezes**

- **#7388**: complete freeze when switching windows. PaneFocused ping-pong; fix PRs
  #6349, #7871 and #8023 are open, #7399 was closed unmerged.

**Crashes and memory**

- **#7861** (Windows, 26+ Claude Code panes): mux server stack overflow on the main
  thread (1 MB PE stack), from recursive tab-tree traversal. The Windows main stack
  matters; macOS's is 8 MB (inferred: less exposed).
- **#7527**: unbounded PDU allocation leads to OOM and stack overflow. Kitty images make
  it worse.
- **#7363 / PR #8209**: closed cli connections stay alive (see headline 6).

**Other**

- **#8007**: `mux_enable_ssh_agent` per-PID socket removed when the GUI exits breaks
  processes that outlive it. Inferred to apply under a mux if the GUI's agent is used.
- **#6981**: under a unix domain, PATH comes from whatever spawned the server.
  Inferred: the first `wezterm cli` or GUI that auto-starts it decides the environment
  of every later pane.
- **#4838**: GUI disabled if quit while a config error window is shown in a mux session.

**Version coupling.** `verify_version_compat` refuses a server whose `codec_vers` differs
(`client.rs:1148-1180`; `CODEC_VERSION = 46` at `codec/src/lib.rs:445`). #5380: "Version
error connecting ... after automated windows wezterm update". Inferred: on nightlies, an
upgrade that bumps the codec means restarting the server, which loses every pane.

### 1.6 macOS process attribution

- `wezterm-mux-server` is a separate binary in `WezTerm.app/Contents/MacOS/` (present on
  this machine).
- Once daemonised it has ppid 1 and its own session (`setsid`).
- Inferred:
  - Activity Monitor and jetsam count it separately from `wezterm-gui`.
  - Scrollback for all panes (`scrollback_lines = 50000` × ~110 panes) moves into it.
  - The GUI keeps per-pane line caches and render state.
  - So a mux does not remove memory pressure. It splits it, and the GUI alone is less
    likely to be the biggest process. If the server is ever the one killed, everything
    dies, as today.
- Today's leading suspects remain open: the GUI memory issues #7363 / PR #8209, and the
  MetalLayer leak fixed in the nightly changelog (#7283).

---

## 2. Windows and WSL

### 2.1 How WSL domains work today

- `wsl_domains` defaults to a list parsed from `wsl -l -v`
  (`docs/config/lua/config/wsl_domains.md`).
- A WSL domain is a `LocalDomain`. `fixup_command` rewrites the command to
  `wsl.exe --distribution <d> [--cd ..] [--user ..] --exec <argv>`
  (`mux/src/domain.rs:271-300`). It runs under ConPTY in whichever process hosts the
  domain, which today is `wezterm-gui.exe`.
- There is **no wezterm process inside WSL**.
- WSLENV: wezterm appends `TERM:COLORTERM:TERM_PROGRAM:TERM_PROGRAM_VERSION`, and a
  `WSLENV` given in `set_environment_variables` replaces the inherited one before that
  (`config/src/config.rs:1604-1633`). That is how wezterm.lua:202's
  `WSLENV = "WEZTERM_PANE"` reaches WSL.
- **When the GUI dies (inferred):** ConPTY handles close, `wsl.exe` exits and the Linux
  processes get SIGHUP. Then WSL's `instanceIdleTimeout` (default 15000 ms, "-1 to
  disable auto shutdown") can stop the distro. Source:
  https://learn.microsoft.com/en-us/windows/wsl/wsl-config.

### 2.2 Ways to make WSL sessions survive

**A. Windows-native mux server hosting the WSL domain.** Promising, untested.

- `wezterm-mux-server.exe` registers every `wsl_domains` entry as a LocalDomain
  (`wezterm-mux-server-impl/src/lib.rs:64-71`).
- `default_mux_server_domain` picks the server's default domain. Its doc says it can be
  any domain except a client one (`docs/config/lua/config/default_mux_server_domain.md`).
- Config: `unix_domains = {{name='unix'}}`, `default_gui_startup_args = {'connect','unix'}`,
  `default_mux_server_domain = 'WSL:Ubuntu'`. Windows AF_UNIX is supported (docs: "even
  Windows").
- `wsl.exe` would then be a child of `wezterm-mux-server.exe` and outlive the GUI
  (inferred).
- Risks:
  - #7861: a stack overflow on Windows with 26+ Claude panes, on 20260117 nightly and
    on the tagged release at 13 panes. This is the closest real-world match to this
    fleet.
  - #5140: separate unix sockets on Windows collapse into one domain.
  - #7264: the client crashes spawning on a mux server.
- **WEZTERM_PANE/WSLENV:** the server's LocalDomain runs the same `fixup_command`, so
  `set_environment_variables = {WSLENV="WEZTERM_PANE"}` should carry the server's id
  into WSL (inferred). The `wsl/wezterm` shim calls `wezterm.exe cli` from WSL. That
  process needs the server socket:
  - either `WEZTERM_UNIX_SOCKET` added to WSLENV (with `/p` or a raw Windows path; the
    value is a Windows path, so pass it unconverted: inferred),
  - or `--prefer-mux` with the variable unset.
  - Without either, `wezterm.exe cli` finds the GUI's `gui-sock` and returns GUI ids.

**B. Mux server inside WSL, documented route.** Dead for WSL2.

- `multiplexing.md`: "Note: this only works with WSL 1. WSL 2 doesn't support AF_UNIX
  interop". The example uses `serve_command = {'wsl','wezterm-mux-server','--daemonize'}`.
- The `proxy_command` bridge over `wsl.exe` stdio hangs at "Checking server version"
  when the GUI spawns it (#7959, open), though it works from a console.

**C. SSHMUX into WSL.** Inferred, not found documented for WSL.

- Run sshd in WSL and connect with `SSHMUX:` (docs: SSH domains start
  `wezterm-mux-server` on the remote end). Needs the Linux wezterm package in WSL at a
  matching codec version.
- Then WEZTERM_PANE, WEZTERM_UNIX_SOCKET and `wezterm cli` would all be native Linux, and
  the `wsl/wezterm` shim would be unnecessary.
- The distro must stay up with the GUI gone: `instanceIdleTimeout=-1`, or systemd plus a
  long-lived process.
- Risks: #8086, #7540, #7765 and #5142 were all reported on SSH domains.

---

## 3. Alternatives

**tmux (plain) inside wezterm**

- The tmux server is its own daemon and survives any terminal dying.
- Pane ids are "unique and are unchanged for the life of the session, window or pane in
  the tmux server. The pane ID is passed to the child process of the pane in the
  `TMUX_PANE` environment variable" (tmux.1,
  https://github.com/tmux/tmux/blob/master/tmux.1).
- Cost:
  - wezterm sees one pane per tmux client.
  - Every `wezterm cli` call, Lua pane API, tab bar and `pane_status` source has to be
    rewritten against tmux (`capture-pane`, `send-keys`, `list-panes -F`).
  - Scrollback and copy go through tmux.
- Claude Code supports tmux natively for agent teams (repo research
  `claude-code-surfaces-and-ecosystem.md`).

**tmux -CC in wezterm**

- Status: merged 2025-03-07 (PR #6602). Nightly changelog: "`tmux -CC` support is now
  very usable" (`docs/changelog.md:132`). So it is in the 20260803 build. Tracking issue
  #336 is still open.
- tmux panes become wezterm panes: `LocalPane` over a `TmuxPty`
  (`mux/src/tmux_commands.rs:193-222`). Inferred:
  - `inject_output` and line reads work.
  - Foreground process info comes back empty.
  - `WEZTERM_PANE` is not in the child's env; `TMUX_PANE` is.
  - wezterm ids change on every re-attach.
- Open bugs:
  - #7661: detach deadlocks the whole GUI when the last window closes.
  - #6828: `split-window` not reflected.
  - #7085: a broken pipe goes unnoticed.
  - #7117, #7656: parser errors.
  - #6806: latency.
- Fixed only after this build: #8001 (keyboard input stalls with tmux 3.7b, closed
  2026-08-04) and #8003.

**zellij**

- Detach/attach sessions, `$ZELLIJ_PANE_ID`, its own layout.
- Resurrection restores layout and commands, with commands held behind "Press ENTER to
  run" unless `--force-run-commands`. Scrollback only with `serialize_pane_viewport`
  (https://zellij.dev/documentation/session-resurrection.html).
- Same fleet rewrite cost as tmux, and a second tab/pane model nested inside wezterm's.

**dtach / abduco / shpool around each `claude`**

- The `claude` process survives. On reattach it sits in a *new* wezterm pane: new id,
  while the env inside claude (hooks read `WEZTERM_PANE`) keeps the old one. So the
  fleet needs its own pane-to-session map, refreshed on reattach (inferred).
- Redraw on reattach:
  - dtach: `-r none|ctrl_l|winch`, default `ctrl_l` (https://github.com/crigler/dtach
    README §5).
  - abduco: suggests dvtm for "incomplete redraws" (README); last push 2023-01.
  - shpool: keeps an in-memory vt100 render and "re-draw[s] the screen" on reattach,
    keeps native scrollback, one client per session. "mac currently still has a few
    tests which don't pass" (https://github.com/shell-pool/shpool README).
- Claude Code's TUI redraws itself on SIGWINCH (inferred, not tested). Terminal-side
  scrollback before the reattach is gone.

**Claude Code background sessions** (2.1.345 here; https://code.claude.com/docs/en/agent-view.md)

- `claude --bg` / `/bg` / `←` start a supervised background session. "Each background
  session is a full Claude Code conversation that keeps running without a terminal
  attached". The supervisor "runs your background sessions so they keep working after you
  close agent view or your terminal".
- `claude attach <id>` puts one in any pane. "Detaching never stops a background
  session". Attached sessions are always fullscreen.
- Limits:
  - "Finished or waiting for your next message, and unattached for about an hour: the
    supervisor stops the process"; pin with `Ctrl+T`.
  - "The supervisor itself stops ... your sessions stop unless a new supervisor connects
    within about a minute".
  - Shutdown stops sessions.
  - `claude daemon --help`: "Service install is disabled in this version — the daemon
    runs on demand".
- Fleet impact (inferred, partly measured earlier in repo `capabilities-2026-10.md`):
  - The worker's env comes from the supervisor, not from the pane it is attached in. No
    `WEZTERM_PANE`, and it exports `CLAUDE_CODE_SESSION_KIND=bg`.
  - State lives in `~/.claude/jobs/<id>/state.json`, not the registry the fleet reads.
  - So pane mapping, tint and state merging all need a new path.
- This is the only option that is native to Claude, has no wezterm dependency and also
  works in WSL.
- `--remote-control` does not change where the process lives.

---

## 4. "No space for split" and the Tab::resize hang

- **"No space for split!"** is a handled error. `split_and_insert` logs and bails when a
  half would be 0 rows/cols or overflow the tab (`mux/src/tab.rs:1967-1994`). It does
  not hang by itself.
- **The hang** is in `adjust_x_size` / `adjust_y_size` (`mux/src/tab.rs:338-405`, and
  `:408-`), still present at HEAD.
  - In the negative branch, a child is shrunk only `if data.first.cols > 1` /
    `data.second.cols > 1`. If neither can shrink, `x_adjust` never changes and
    `while x_adjust != 0` spins.
  - The 1-cell guard also ignores a nested subtree's own minimum. The outer loop can push
    a child below what its splits need, and the inner call then spins.
- **Upstream:**
  - PR #8030 (2026-08-07, open): "`wezterm-gui` can wedge permanently with one thread
    pinned at 100% CPU ... every pane subprocess stays alive ... Recovery is a debugger or
    killing the process". The hung process had "`y_adjust = -1`, `first.rows = 1`,
    `second.rows = 1`".
  - PR #8133 (2026-09-04, open): hit "while attaching to a remote `wezterm-mux-server`",
    macOS stack `TermWindow::new_window → Tab::resize → adjust_x_size (looping)`.
    Guards with `compute_min_size`.
  - PR #8412 (2026-11-27, open): proportional resize. "Shrinking a tab could hang the
    GUI **or the mux server** ... it holds the tab's lock".
  - Issue #7765 (macOS, SSHMUX, 2026-04): adjust_y_size dead loop on startup.
  - Issue #8292 comment: hang when shrinking after an unzoom in a mux client.
- **Not fixed** in any merged commit up to `0182152`.
- **Under a mux, the hang moves into the server (inferred).** The server resizes
  LocalPanes and back-propagates split sizes (`mux/src/tab.rs:614-631`,
  `sessionhandler.rs:642-654`). If the loop hits there, all panes freeze: pty reads stop,
  so Claude processes block on writes. They are not killed, though, so a stuck *GUI* is
  recoverable and a stuck *server* is not (kill = all panes die).
- **Mitigation (inferred):** keep a minimum pane width/height in the fleet's split logic,
  or build with #8133/#8412 applied.

---

## 5. Comparison

| option | survives GUI crash | pane ids stable | fleet changes | Windows/WSL | main risks |
|---|---|---|---|---|---|
| today (local panes + resurrect) | no; restore + `--resume` | no | none | same | GUI death loses in-flight turns, background shells |
| unix domain + mux server (macOS) | yes, while the server lives | server ids yes (`WEZTERM_PANE`, cli); GUI Lua ids no | wezterm.lua: `pane_id()` mapping, `inject_output`, foreground-process checks, `get_lines_as_text` blanks, user vars re-sent after attach, restore moves to `mux-startup`; scripts mostly unchanged | Windows mux server + `default_mux_server_domain` WSL (untested), or SSHMUX into WSL | #8298/#7692 cli load, #8217 freeze, #8086 storm, resize hang inside the server, codec-locked upgrades, a server crash or OOM kills all |
| tmux inside wezterm | yes | yes (`%N`, `TMUX_PANE`) | rewrite every wezterm pane call and the tab-bar state source | tmux in WSL, natural | nested UI, scrollback via tmux, large rewrite |
| tmux -CC in wezterm | yes (tmux server) | tmux ids yes; wezterm ids no | as tmux, plus wezterm ids change on re-attach | tmux in WSL; GUI-side -CC on Windows had stack overflow fixes | #7661 GUI deadlock, young integration, #8001 not in 20260803 |
| zellij | yes | zellij ids | as tmux | yes | resurrection holds commands; second layout model |
| dtach/abduco/shpool per claude | yes | no; env `WEZTERM_PANE` goes stale | session-to-pane map refreshed on reattach | yes (all Linux) | redraw quality, shpool macOS tests failing |
| Claude `--bg` + `attach` | yes (supervisor) | no pane identity at all | state from `jobs/`, no `WEZTERM_PANE` in hooks | yes | idle sessions stopped after ~1h (pin), supervisor death stops all in ~1 min, attached view fullscreen only |

## Sources

- wezterm source at `01821526971234923bc13a67bb3296556b56260f`:
  https://github.com/wezterm/wezterm/tree/01821526971234923bc13a67bb3296556b56260f
- Docs: https://wezterm.org/multiplexing.html, https://wezterm.org/cli/cli/index.html,
  https://wezterm.org/config/lua/pane/inject_output.html,
  https://wezterm.org/config/lua/pane/get_foreground_process_info.html,
  https://wezterm.org/config/lua/gui-events/gui-startup.html,
  https://wezterm.org/config/lua/mux-events/mux-startup.html,
  https://wezterm.org/config/lua/config/default_mux_server_domain.html,
  https://wezterm.org/config/lua/WslDomain.html, https://wezterm.org/changelog.html
- Issues: https://github.com/wezterm/wezterm/issues/ +
  4187 5832 7842 6027 8298 7692 8217 8086 7861 7527 7363 5142 7331 8358 8292 7388 7765
  5141 6719 7097 4922 6947 6674 6981 8007 4838 5380 5140 7959 7264 336 7661 6828 7085
  6806 8001 8003
- PRs: https://github.com/wezterm/wezterm/pull/ + 8030 8133 8412 8209 8131 6062 6349 7871
  8023 6602
- https://github.com/MLFlexer/resurrect.wezterm (README, issue 41)
- https://learn.microsoft.com/en-us/windows/wsl/wsl-config
- https://github.com/tmux/tmux/blob/master/tmux.1, https://github.com/tmux/tmux/wiki/Control-Mode
- https://zellij.dev/documentation/session-resurrection.html
- https://github.com/shell-pool/shpool, https://github.com/crigler/dtach,
  https://github.com/martanne/abduco
- https://code.claude.com/docs/en/agent-view.md; `claude --help`, `claude daemon --help`
  (2.1.345)
