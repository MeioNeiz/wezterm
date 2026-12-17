# Sessions that survive WezTerm dying (11 Dec 2026)

Four GUI deaths on 11 Dec took every Claude session with them. Two causes, both measured.

## cause 1: the narrow-split hang, set off by AeroSpace

- `sample` of the hung wezterm-gui (100% CPU, `wezterm cli` unanswered): all 1248 samples on
  the main thread in `mux::tab::adjust_x_size`, reached from `-[NSWindow
  _setFrameCommon]` via `NSAccessibilityEntryPointSetValueForAttribute` ->
  `TermWindow::scaling_changed` -> `apply_dimensions` -> `Tab::resize`. An accessibility
  call resized the window: AeroSpace
- `aerospace.toml` sends every `com.github.wez.wezterm` window to workspace 1, tiled. A
  second WezTerm window (a `wezterm connect`, `cc-spawn --window`, `cc-handover --new
  --window`) halves the main one; a tab of 4 splits cannot shrink that far and the loop
  never ends. Reproduced by accident at 13:49 opening a test GUI
- No crash report, no log line: the only way out is a force quit, which is SIGKILL
- The uncommitted `load_state` pruning in wezterm.lua only stops a saved sliver hanging
  the next start; it does not stop a live resize
- Fix to try: AeroSpace `layout floating` for WezTerm windows (a floating window is never
  resized by it), or float every WezTerm window but the first. Then check whether
  `scaling_changed` also fires on a monitor change (laptop <-> ultrawide)

## cause 2: memory

- 09:09 was macOS's "out of application memory" window (21 orphaned nvims, ~100 GB; fixed
  by an nvim watchdog in ~/.config/nvim/init.lua, uncommitted there)
- 13:3x: the Colima VM (d5-core local Supabase) held 10 GB+ on a 24 GB Mac, swap 13.2 of
  14.3 GB, 80 MB free. Its 11 containers use ~1.2 GB. Capped to 4 GB in
  `~/.colima/default/colima.yaml`; VM 3.4 GB after restart
- The memory window charges processes started from a terminal to the terminal, so
  WezTerm is what gets quit
- ~/.claude/fleet/memguard.log stops 2 Nov: that guard was never a service. Jacob: no
  new guard for now

## experiment: wezterm-mux-server (unix domain), isolated socket

Rig: scratch config with `unix_domains = {{ name = "exp", socket_path = ... }}`,
`wezterm-mux-server --daemonize`, panes spawned with `WEZTERM_UNIX_SOCKET=<sock> wezterm
cli spawn/split-pane`, GUI via `wezterm-gui --config-file x.lua connect exp --class x`.

| test | result |
|---|---|
| spawn, split, workspaces, send-text with no GUI at all | all work |
| `wezterm cli get-text` against the server | 9 ms |
| `WEZTERM_PANE` inside a pane | the server's pane id |
| `kill -9` the attached GUI | tick processes keep running, server lists every pane |
| reconnect a fresh GUI | 0.7 s, every workspace and split back |
| 104 panes in 25 workspaces | reattach still under 1 s; server 46 MB, GUI 491 MB |
| GUI Lua `pane:pane_id()` | **its own numbering, not the server's** (GUI 2 = server 1) |
| GUI Lua on panes not on screen | no text, no cwd, no foreground process, no user vars |
| `gui-attached` event on a `connect` GUI | never fired; `update-status` does |

So a mux server does what we want for survival, and costs little. What it breaks:

- every join between a Lua pane id and a `WEZTERM_PANE`-keyed file (pane_status, the
  session map, cc-tint paint records, pane-read) needs a mapping, and the GUI cannot see
  user vars or text of hidden panes to build one. The scripts would have to talk to the
  server socket only, and wezterm.lua get state from files keyed by server id plus a
  server-id <-> GUI-id map (open question: does the Lua API expose a client pane's
  remote id; check `mux/src/domain.rs`, `wezterm-client` ClientPane)
- foreground process name/info is local-only: anything in wezterm.lua that asks it (the
  restore's `alt_screen_active and pane_tree.process`, zsh checks) goes blind
- the resurrect plugin's restore is no longer needed for a GUI crash, only for a server
  death or reboot

## not yet done

- the desk research, cited: `session-survival-sources-2026-12.md`. What it adds:
  - no API gives a GUI pane's remote id (wez, #4187); user vars empty after reconnect
    (#5832); `inject_output` a no-op on mux panes (#7842)
  - the narrow-split loop is still at upstream HEAD (open PRs #8030, #8133, #8412) and
    #8412 says it can hang the mux server too: then killing it loses every pane
  - open PR #8209: each `wezterm cli` connection keeps its channel alive while panes are
    idle; #7363 traced 7.34 GB to a poller calling `wezterm cli` every 1-2 s. Measure
    wezterm-gui's footprint against the fleet's cli rate before re-architecting
  - Windows: today WSL panes are `wsl.exe` children of wezterm-gui.exe and die with it.
    Untested best bet: Windows `wezterm-mux-server.exe` with `default_mux_server_domain =
    "WSL:Ubuntu"`; #7861 is a Windows server crash with 26 Claude panes
- AeroSpace floating: done (aerospace.toml `layout floating`; wezterm.lua maximises at
  `gui-attached`, untested until the next start)
- the restore's wrong sessions: `tag_claude_panes` matched saved panes to live ones by
  cwd + start second, so two claudes resumed in one cwd in one second (Enter on several
  after a crash) shared an id. Now keyed by the pane's left/top in its tab, start time as
  a guard. The `-` expires_at: the statusLine wrote a resume's empty prompt_cache over the
  last expiry; it keeps the last one now

## experiment: the cli-channel leak (#8209), 20260803

- isolated `wezterm-mux-server`, 4 panes printing 5 lines/s: 14 MB; 5000 `wezterm cli
  list` in 37 s took it to 18 MB, back to 15-16 MB and flat for 4 min after
- the live GUI: 500 calls +4 MB; over 6 min 365-395 MB at 103-106 panes, no trend
- the fleet's own rate: 0 calls caught in 2026 `ps` samples over 60 s (a call lasts ~8 ms,
  so well under 10 a minute), against #7363's one every 1-2 s
- not reproduced and not our rate: not a cause of today's deaths
- one `wezterm-mux-server` per user on macOS: its pid file is fixed at
  `~/.local/share/wezterm/pid` (`XDG_DATA_HOME` does not move it); a second one exits

## mux mock: Jacob's ask (15:00), findings so far

Ask: mock the fleet under a `wezterm-mux-server` and test every path against it, since
the WSL side must run under a mux server too: one design for both.

- the server's own Lua: `mux-startup` fires, `wezterm.time.call_after` never does (no
  error). Periodic work cannot live in the server's config
- no GUI-side join to the server's pane id, confirmed in source (wezterm-client
  `clientpane.rs`): `pane_id()` is `local_pane_id`, `get_metadata()` holds only `is_tardy`
  and `since_last_response_ms`, no `tty_name`. The join has to be structural: workspace,
  window and tab order, pane left/top, from the server's `wezterm cli list`, which
  `cc-roster --digest` already runs
- scripts: inside a server pane `WEZTERM_PANE` is the server id and `wezterm cli` reaches
  the server, so pane-keyed files stay consistent. Shell-outs from wezterm.lua inherit the
  GUI's socket and would see GUI ids: they must set `WEZTERM_UNIX_SOCKET` to the server's
- subcommands the scripts use (all via `bin/wzcli`): list 20, send-text 8, get-text 8,
  kill-pane 6, split-pane 4, list-clients 4, activate-pane 4, spawn 2,
  move-pane-to-new-tab 2, zoom-pane, set-tab-title, adjust-pane-size
- rig: `mux-mock/` (rig.sh, a stub claude, test.sh). Scratch HOME under `$TMPDIR`, the
  repo's bin/, hooks/ and statusline.sh linked in, cc-toast a log line. The stub is a
  binary named claude (ps sees it, hooks climb one shell to its tty) that writes the
  registry, a transcript, an input box ccx can read, runs SessionStart/working/done/ended
  and the statusLine, and applies /rename. **HOME moves the pid file**, so it runs beside
  a live server (the "one per user" above holds for one HOME only)

### headless results (15:20): 55 checks, all pass

Every path the scripts own works under a mux server with no change, because inside a
server pane `WEZTERM_PANE` is the server's id and `wezterm cli` reaches the server:

- hooks: map, state records (sid in field 4), cc-tint paint, statusLine context, the
  nested-claude guard
- readers: cc-roster (+ `--row`, `--digest`), cc-fleet `--tsv`/`--brief`, cc-peers,
  cc-board `--tsv --all` (11 fields) and `--once`
- wz: tree, read, grep, top, last, send/key (and the cold refusal, `--force`), wait,
  notify (log + toast with the server pane id), toasts, go, events daemon, break, join,
  rmws, successor
- cc-spawn: tab, `--squeeze` split, `--window --workspace`, `--shell`, a held name refused
- cc-handover `--new`: brief typed as the successor's first prompt, source renamed
  `-old`, successor takes the name, source closed once stopped, succession, digest reaps
- wzcli's guard: killing a workspace's last pane leaves a shell there

What differs headless, all by design: `list-clients` is empty, so `wz go` only
activates (no workspace switch) and `wz reflow` refuses without `--window`.

### what is left: the GUI side

Everything that crosses into wezterm.lua carries server pane ids, and Lua's `pane_id()`
on a `connect` GUI is the GUI's own. All of these break until a map exists:
`wezterm-sessions/`, `wezterm-state/`, `cc-tint-painted/` and the digest (pane_status, tab
bar, colours), actions.d (`tabbeside`, `jump`, `goto`), pane-read (written by Lua, read by
cc-board and cc-toast), notify-log and kev-pick (LEADER+t/T), cc-toast `--pane`, and the
15 shell-outs from Lua (they inherit the GUI socket: set `WEZTERM_UNIX_SOCKET` to the
server's). One place to translate: Lua builds `server id <-> GUI id` from structure
(workspace, window and tab order, pane left/top) against a server listing; the digest
could carry those columns, since `cc-roster --digest` already lists the server.

One design for both: on WSL the documented route is the same shape, a Linux
`wezterm-mux-server` inside WSL with the Windows GUI as client (`unix_domains` with
`serve_command = { "wsl", "wezterm-mux-server", "--daemonize" }`), so scripts in WSL talk
to a local server exactly as on macOS and this rig runs there as is (needs `cc`).
Untested.
