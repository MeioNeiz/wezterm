# State files: formats, writers, readers

Every field is tab-separated unless said otherwise, and an absent value is written `-`
wherever a reader splits on whitespace (an empty column folds into its neighbour).

## read, written by Claude or by Kev

Every path here is under `~/.claude`, whichever account a session runs on: another
account's folder (`~/.claude-personal`) is links back into it (cc-account), so readers
never look anywhere else. **`~/.claude/accounts`** is the map, `<name> <folder> <email>
<dirs>...`, out of the repo; read by cc-account, and via `--lib` by statusline.sh,
cc-spawn and hooks/cc-limits.sh. Beside it, out of the repo and written by hand or
cc-account: **`account-overrides`** `<name> <folder> <until epoch>`, a folder lent to
another account, expired lines ignored and dropped on the next write. Shared by every
machine, the repo's `account-limits` linked by setup.sh (a real file is moved aside):
**`account-limits`** `<name|*> <folder|*> <5h|7d> <stop> [warn]`, stop a percentage or one
a calendar day of the window (`11,23,47,65,90`); `<name|*> <folder|*> unlock <Mon..Sun>
<HH:MM> [stop]` lifts the 7d ones there from then to the weekly reset, but for its own stop; 5h caps hold. `<name|*> <folder|*> fallback <account> [handover]` moves a session there
at a cap. `<account> <folder> no-spawn` blocks cc-spawn native Claude launches
there, including resumes and replacements. Running sessions keep their caps.
**`cache/limits/<acct>-<win>-<reset>-<level>`** marks a toast sent, once a
window; **`cache/limits/moving-<sid>`** a fallback switch started, honoured 15 min; both
pruned after 8 days.

- **`~/.claude/sessions/<pid>.json`**, the registry. name, status, cwd, session id,
  `statusUpdatedAt` (when its last request finished), `waitingFor`, and `formerNames`, the
  addresses it has been renamed away from. A name is not a stable address: cc-roster
  resolves the old ones, and emits every name lowercased with spaces folded to hyphens,
  because a background session is named after its task. `statusline.sh` and `cc-colour`
  read the registry direct and fold the same way: change the fold in all three. The four
  ways a name moves: `docs/tools.md`. Statuses include `waiting` (stopped, wants an
  answer) and `shell` (turn over, a background shell still running: level-triggered, so it
  reads as parked with no expiry)
- **`~/.claude/jobs/<id>/state.json`**, background sessions, which have no registry file.
  `needs` is what one wants from Jacob, plus `detail`, `inFlight`. cc-fleet `--jobs`,
  `--job <id>` and a line in `--brief`
- **`~/.claude/history.jsonl`**, every prompt Jacob has sent, for the age column
- **`~/.cache/kev/asks/<sid>`** `verdict\tp\tepoch\tuuid\trank`, the final reply judged blocked,
  offer or done (kev-mcp `hooks/stop-asks.py`). In cc-board a verdict overrules the "?"
  rule both ways; absent means fall back. `~/.cache/kev/drift/<sid>.json` while a run
  looks off task: "drifting?" on a working frame. Both via `read`/`-e`, no fork
- **`~/.claude/session-colours`** hand-pinned hues, `<sid>\t<hue>`, cc-colour

## the pane map and the hook record

- **`~/.claude/wezterm-sessions/<pane>`** pane -> session id. Written at SessionStart and
  **rewritten on every state event**: a second Claude started inside a pane runs its own
  SessionStart, takes the map and exits, leaving the resident session with no address
  (`wz last <name>` fails, cc-roster shows pane `-`). Each turn takes it back
- **`fleet/t3-panes/<pane>.json`** the T3 thread a pane shows, by cc-t3-ui
  (`fleet/t3_link.py`): thread, sid, driver, name, cwd, state, seen, and the UI's pid, start,
  opened, at. Not in `wezterm-sessions`, whose readers resume natively. Rewritten every 20s,
  counts only while that process runs in a terminal, removed on leaving. `cc-codex registry`
  adds these rows, so cc-roster has them; `join()` there says whose state counts: the registry
  while T3 has a live Claude, else the link, `unknown` once it is over 75s old or T3 is lost
- **`fleet/t3-threads/<sid>.json`** thread, driver, name, cwd of each session cc-t3-ui has
  shown, kept: `cc-spawn --resume` refuses those
- **`~/.claude/wezterm-state/<pane>`** `state\tepoch\tdetail\tsid`, from five hooks:
  - `working` UserPromptSubmit; `done` and `parked` Stop, parked when a `background_tasks`
    entry is still running, or detail `cron` when `session_crons` has an entry (a /loop
    or wakeup that starts the next turn itself; 4h cap); `asking` PermissionRequest, Notification as the backstop;
    `errored` StopFailure; `ended` SessionEnd
  - **parked** is a finished turn waiting on its own background work, which since fork mode
    and background subagents is the difference between finished and not. Nothing writes
    when that work ends without a turn, so **every reader expires parked**: 30m for a
    `monitor` (its limit since 2.1.271), 4h otherwise (a terminal session's background
    shells have no limit since 2.1.288); constants in wezterm.lua, cc-roster, cc-board.
    The Monitor tool's watch reaches Stop as `shell`, not `monitor` (only MCP and
    WebSocket ones say monitor). A parked `shell` also ends once the registry reads idle
    after it: the registry's `shell` status tracks exactly those tasks (seen 2026-10-05:
    `shell` from the Stop second until the watch ended). An artifact's live-update
    subscription (a `monitor` every publish arms, never ending) parks nothing: the hook
    drops it (2026-12-10, handed-over sources kept open 30m)
  - **errored** exists because Stop does not fire when a turn dies on an API error.
    Detail `rate_limit` reads as parked "resumes HH:MM" in every reader while
    `cache/rate-limits` holds the first reset after the record, until 5 minutes past it:
    Claude resumes it then (`autoContinueAtUsageLimit`). Notification writes
    `rate_limit_stale` (slept through the reset, waits for Enter) or `rate_limit_disabled`
    when it will not, which stay errored. Rule in wezterm.lua's `rate.resume_at`,
    cc-roster, cc-board. cc-roster reports it busy with that detail; the switch watcher
    reads that as idle, and `cc-limits.sh failed` (StopFailure) moves such a session to
    its fallback when that has room
  - an **asking** record is dropped once the registry has moved past it: Esc on a dialog
    ends the turn with no Stop
  - `detail` is the tool for asking, the error kind for errored, the task type for parked,
    empty otherwise: **never `IFS=$'\t' read` it**. awk -F'\t' and Lua are fine
  - `sid` is the writer, because **panes outlive sessions**: a /clear or restart leaves the
    next session wearing the last one's record until its first prompt. SessionStart clears a
    record not its own and every reader drops one whose sid is not the pane's. Records from
    before 2026-09-04 have no sid and are trusted

## written by these scripts

- **`cache/context/<sid>`** `used_pct, window_size, epoch, expires_at, ttl_s,
  recache_tokens, hit_pct, 5h_pct, 5h_resets, 7d_pct, 7d_resets`, by the statusLine on
  every render; the rate fields are only its own memo for `cache/rate-limits`. A render
  with no prompt_cache (a resume before its first call) keeps the last expires_at..hit_pct. Claude hands these to the
  statusLine and nowhere else: not the registry, and a transcript has tokens but not the
  window to divide by. Readers: cc-board, cc-fleet, cc-handover, wz, wezterm.lua, kev-mcp
  stop-asks (field 1), cc-context-nag (fields 1, 2, 12, 13 and 17). Old files have
  three fields. Fields 12 to 16, where present, are measured tokens, model ID,
  display deadline (0 for last idle or Claude), source, and Codex handover
  threshold in tokens. Field 17 is the measurement epoch, distinct
  from an update of Claude rate fields. Codex fields 18 and 19 are effort
  and reviewer. Unknown values are `-`. cc-board can also scrape the visible statusLine, which needs the pane on
  screen
- **`cache/context-nag/<sid>`** warning level and model/window/role/threshold
  profile. cc-context-nag suppresses repeats within that profile.
  `<sid>.typed` epoch of Jacob's last prompt there (its `prompt` mode; 10 min = attended,
  hand over with `--keep`); 0 after a cc-spawn prompt (CC_SPAWN_PROMPT), which is not his.
  Also read by legacy cc-handover --keep, which closes the source 10 min after it.
  Named coordinator transfers retain the source.
- **`cache/rate-limits`** `epoch, 5h_pct, 5h_resets, 7d_pct, 7d_resets, spend`, for
  `~/.claude`'s login; **`rate-limits-<name>`** the same for each other account
  (cc-account), the statusLine picking by its `CLAUDE_CONFIG_DIR`. `rate-limits.<pid>` is a
  write in progress, skipped. A `rate_limit` record does not say whose account died, so a
  reader takes the earliest reset of any file that fits it. The payload does not name the
  account, so a statusLine writes when
  its figures changed since its own last render (a new response), else at most every 5s
  refreshes the epoch only if it agrees with the file: an idle pane re-renders its last
  response's, maybe another login's. Never merge on "later reset wins": another account's
  window can reset later and sticks. Two other writers. `cc-limits.sh failed`, when a turn
  dies on the usage limit, writes that window as 100 with the server's reset
  (`rate_limit_info.resetsAt`), the rest kept. A statusLine overwrites it only with a
  newer response's figures, as it does any other. `fleet/t3_limits.py` for T3's Claude
  agents, which have no statusLine: from the `rate_limit_event`s in T3's
  `userdata/logs/provider/events.*.log`, account by provider instance, epoch the event's
  own. Newest wins, not highest; a later reply only renews figures it agrees with. Run by
  `acct_t3_limits` (cc-account): cc-limits.sh in a T3 agent, `cc-roster --digest`,
  `cc-account limits`, cc-pace
- **`cache/t3-limits`** epoch of that reading, then JSON: how far into each log (by inode)
  and each T3 session's last figures. No message text. Lock: `t3-limits.lock`
- **`cache/limits/blind-<acct>`** `first last told since file`, by cc-limits.sh `tool` in a
  T3 agent whose account's file is over 10 min old after a reading: T3 gives no figure.
  Told (one toast a window, `limits/<acct>-5h-<reset>-blind`) from 60s on. True only while
  `file`'s epoch is still `since`. Stops nothing. Readers: cc-board, cc-account limits
  Right status: `5h N% HH:MM`, hidden once 10 minutes old or past its reset; `▲ out
  <when>` once a window is 10 points ahead of an even burn (not in its first tenth) or,
  from 75%, on any burn that runs out before the reset; red when that is under a quarter
  of the window away; the 7d figure only then or past 75%
- **`fleet/t3-move/<thread>/`** by `fleet/t3_move.py`: `asks` one JSON a line (at, kind, want,
  here, to, sid, text) that cc-limits.sh blocked or cut; `sending.json` what T3 is being given,
  resent as the same command if that was cut short; `state.json` the last move (from, to, sid,
  used, until: no other move before it; stay: no soft one); `note.md` what `cc-account moved`
  printed; `stay` never leaves its account; `parked` waits for room
  on any account (thread, here, cwd, since); `promise-*` notes of t3-finish meanwhile; `left-<epoch>` asks of a move that failed.
  `cache/limits/compacted-<sid>` a T3 agent just compacted, taken by its next hook
- **`cache/privacy-dots`** `time\tkind app, ...` by cc-privacy, one line per change in
  what holds the privacy dot or location, ignored apps left out; empty field is nothing on.
  Appended forever (a few lines a day). Reader: `cc-privacy`
- **`cache/fleet-digest`** `#<epoch>`, then `pane, sid, status, waitingFor, seen_ms` per
  pane with a live session. Claude rows with a known absolute folder append
  `claude, cwd`. Windows matches the session map before using the folder.
  Older five-field rows fall back to the shell or workspace folder on Windows.
  Codex rows append `codex, name, cwd`. A pane showing a T3 thread appends
  `t3, name, cwd, thread`, and is saved and restored as cc-t3-ui. `cc-roster --digest` writes it whole and renames it; wezterm.lua
  asks for one when it is over 5s old. It is how the registry reaches Lua, which cannot
  afford a jq over 38 files a second; the epoch is inside because Lua has no stat
- **`cache/share-snap`** Windows only. `#<pid> <tick> <ticks>`, then per file
  `\x01<path under ~/.claude>\x02<bytes>`: every file in wezterm-state/, wezterm-sessions/,
  cache/context/, plus fleet-digest, notes.tsv, succession, session-colours,
  session-colours-auto and the complete rate-limits files. The synthetic `@poll`
  entry is 0 for an empty action queue and 1 for pending work in either queue.
  A moving snapshot with this entry covers the pins and rates. Older writers
  omit it, so the GUI still probes those paths and the queue directly.
  `bin/cc-share-snap` (perl, one
  copy by flock on `share-snap.lock`) rewrites it every 0.5s for 30 min; wezterm.lua starts
  it and serves those paths from it while the counter moves, so up to ~1.5s stale
- **`fleet/archived/<sid>.json`** is written atomically by the MeioSim retirement
  timer before it closes a native Claude tab. Fields are sid, name, account, workspace,
  pane, pid, cwd, saved and cold (epoch seconds), and reason. The original transcript
  stays under projects. `cc-restore archived` filters out live sessions. A
  `.opening-<sid>-<saved>` directory prevents duplicate restores for that generation.
  A later archive gets a fresh saved timestamp. See docs/notes/agent-archive.md.
- **`fleet/restore/<run>.tsv`** `#<saved epoch>`, then `sid, name, account, workspace, pane,
  cwd, cold_at, state, last reply` per roster session with a pane, `-` when absent. A run is
  one GUI process (wezterm.lua `GLOBAL.run_id`); every workspace save rewrites its run's
  file through `cc-restore --save`, handing it the pane -> workspace map. **`current`** the
  running run, written at gui-startup (`--mark`) and by each save, so the newest other run
  is what the last shutdown left. Reader: `cc-restore`. Pruned after 8 days. account is
  `t3=<thread>` for a pane showing one: opened in cc-t3-ui again, warm or cold
- **`cache/pane-read`** `focus\t<pane|->\t<looking>`, then `pane, left_at, marked`: what
  Jacob has read. wezterm.lua writes it on focus moves (it lives in `wezterm.GLOBAL`, this is
  the mirror); cc-board and cc-toast read it. Unread: hook record done or parked with an
  epoch after `left_at`, or marked (LEADER+U), and not the pane he is on. First sight is a
  baseline, never unread. Leaving updates `left_at` only after 2s on the pane
  (`READ_DWELL`): passing through is not reading
- **`cache/board-tails/tail.<pane>`** `last_line\x1fctx_pct\x1fkey` by `cc-board --tsv`:
  a pane's screen read, reused while `key` (hook kind, since, sid, geometry) holds and the
  hook says done or errored. Pruned to live panes on each `--tsv --all`. Reader: cc-board
- **`cache/kev-pick`** `#<epoch>\tfrom <pane>`, then `n, pane, score, why, name`: LEADER+t's
  ranking of every pane, yours included. Written by the `pick` action and every 2s while
  `cache/cc-toast/` has a slot; cc-toast orders its stack by `score`
- **`cache/notify-log`** `epoch, pane, rank, title, sid, body` per `wz notify`, `-` when
  absent, trimmed to 200; lines before 2026-10-01 stop at title. What LEADER+t (Kev's top
  unseen) and LEADER+T (newest) jump to, skipping a pane that now holds another session,
  and what `wz toasts` lists
- **`cache/notify-mute`** one epoch: `wz notify` plays no sound (nor `--say`) before it.
  Written by `wz mute`, removed by `wz mute off`
- **`cache/cc-toast/<slot>`** `<pid> <height> <sticky 0|1> <started_ms> <rank> <pane|->`,
  space-separated, rewritten when a pill opens. The slot is an id; the stack is ordered by
  the pane's kev-pick score, else rank, newer first on a tie. Past five the last in that
  order goes, non-sticky first
- **resurrect `state/live_workspaces`, `state/closed_workspaces`** (in the plugin's dir
  under `~/Library/Application Support/wezterm/plugins/`) one name a line. The manifest is
  what gui-startup restores, rewritten each save; a name on it that a save finds gone is
  prepended to the closed list (max 20), which LEADER+w offers back. `state/workspace/
  <ws>.json` is never deleted, so the files decide what returns, not the dir. Saves go
  to `<ws>.json.tmp`, then renamed in with the last good one kept as `.json.bak`; a load
  takes the first of json, tmp, bak that parses. A workspace with none comes back as one
  shell in its home (`workspace_homes`)
- **`fleet/actions.d/`** the shell -> Lua queue, one file per action, written aside and
  renamed in. Lua drains by name every 0.1s, or on Windows every second after
  the previous scan finishes. On Windows only the fallback timer skips empty
  queues based on `@poll`. A `wz_poke` bypasses this hint. Action bodies never
  enter the snapshot and still require a successful rename. `jump\t<pane>` is a toast click, run
  in-process like LEADER+t; `goto` is wz go; `tabbeside\t<new pane>\t<anchor pane>` is
  cc-spawn's, moving a new tab right of the anchor's; `save` is `wz rmws`'s, rewriting the
  resurrect manifest at once, after `forget\t<ws>` takes it off the manifest and the closed
  list; `reopen\t<ws>` restores a closed one without switching to it. The old single `fleet/actions` file
  still drains
- **`fleet/notes.tsv`** cc-note: `sid, at, flags, progress, status`, one line per annotated
  session. Read by the statusLine, cc-fleet and the tab bar. `fleet/todo/<sid>`,
  `fleet/log/<sid>` are read on demand only, never on a timer. Flag `hold` (only Jacob
  wakes it) keeps its why in `fleet/hold/<sid>`, one line; readers: hooks/cc-hold.sh,
  cc-peers, cc-fleet, statusline.sh, wz, cc-handover (via `cc-note held`)
- **`fleet/switch/<sid>`** `to\tuntil epoch (0 none)\tname\tqueued epoch`, a queued
  `cc-account switch`, its follow-up prompt in `<sid>.then`; written by cc-account, read
  and removed by its watcher (`.watcher/pid`, a mkdir lock), read by cc-handover --new
- **`fleet/gathered/<receiver pane>`** `pane\tsid\tname\tepoch` per source of a gather (the
  epoch is the handover's, for ccx's grace on a `shell` source), written by cc-handover,
  read and pruned by ccx (it keeps what it could not close); reaped with the pane by
  `cc-roster --digest`. Beside it, a plain `--new`'s `<receiver pane>.name`, only when
  cc-handover could not move the name before spawning: the source's name, which ccx
  moves to the receiver once it is busy (source to `-old`
  first; `ccx --take-name` for a `--keep` source, which stays open), then deletes, or drops when a third live session holds the name; `ccx --held`
  reads the lists for cc-fleet --brief; cc-handover --new reads them for a source's live
  successor, refusing a second without `--again`
- **`fleet/succession`** `epoch, src_sid, src_pane, dst_sid, dst_pane, src_seen` per
  source, by cc-handover beside `gathered` (--new, and a gather --to), trimmed to 200.
  `src_seen` is when Jacob last left the source (now if he is on it), since pane-read
  forgets a closed pane. Once a source's pane closes or holds another session, its toasts
  go to the furthest live successor: cc-toast (via `wz successor`), wezterm.lua's
  `recent_toasts` (LEADER+t/T), `wz toasts`
- **`fleet/handover/<name>-<stamp>.md`** cc-handover's briefs, each source's screen
  beside it as `<name>-<stamp>.<source>.scrollback.txt` (cc-handovers globs `*.md`, so
  keep that suffix off it). Reaped by `cc-roster --digest`: screens after 3 days, briefs
  after 14 (only names matching cc-handover's stamp); cc-handovers writes
  `fleet/handover-days/` (`HANDOVER_DAYS` overrides), read by the vault's /weekly-review
- **`cache/wz-events.jsonl`** wz's event log, `wz-events.pid` beside it
- **`session-colours-auto`** hand-pin format, by cc-tint when a new session would reuse the
  colour of the one it replaced. Hand pins win. `cache/cc-tint-painted/<pane>`
  `<sid>\t<hue>`: what was last painted, since a pane's colour cannot be read back
- **`cache/titles/<sid>`** `mtime\x1fchecked_at\x1ftitle`, cc-peers' memo. An `mtime`
  of `sl` means the statusLine wrote it from `session_name`. On WSL, cc-spawn can
  reuse that name as a static pane title on resume without renaming the session.
  `cache/fleet-rows` cc-fleet's rows, 8s. A difference from `fleet-live` in
  session ID, pane, name, state or detail forces a rebuild. Explicit
  `--stale-ok` allows one extra 8s interval for matching rows only.
  `cache/jobs-seen/<id>`, `cache/job-rows`
- **`cache/statusline/<sid>.line`** the statusLine's own: the payload key, epoch, then the
  line's pieces before fitting (key starts `v3`; bump it when the layout changes). A 2s refreshInterval render with the same payload only
  refits them to `$COLUMNS`; 30s old or older than `fleet/notes.tsv` renders in full.
  `cache/statusline/<sid>` alone is its whole-transcript title scan
- **`~/.cache/kev/cc-sort-pairs.json`** cc-sort's p(same topic) per pair, a day;
  `cc-sort.jsonl` its plans. `~/.cache/kev/cc-watch/` its pid, run.log, asks.jsonl
- **`cache/cache-write-price`** `cents_per_Mtok\tepoch`, from the last SessionStart resume
  that priced itself (`estimated_cache_write_usd / context_tokens`); cc-fleet's `$` on a
  cold resume, $8/MTok until one has been seen
- **`cache/reap-stamp`** `cc-roster --digest` reaps at most hourly: state and map files for
  panes wezterm no longer has, maps naming an unknown session after a day, titles and
  context a week after their session is gone. Skipped when wezterm answers nothing
- **`cache/cc-enums/<version>`** `set\tvalue`, sorted (`LC_ALL=C`): the value sets cc-doctor
  read from that Claude Code binary. Beside it `<version>.diff`, `#from <prev|->` then
  `+|-|!|*\tset\tvalue` (`!` a set no longer found, `*` one not read before), and empty
  markers `<version>.announced` (toasted, or nothing to toast: the digest's fast path) and
  `<version>.ack` (readers told; the check stops failing). Never pruned; 3KB a version

## dependencies between them

`statusline.sh` sources `cc-colour` and reads `fleet/notes.tsv`, so it moves with the
palette and with cc-note's format. All paths above without `~` are under `~/.claude/`.

## time

Cold is past `expires_at`, which drops to 5m in overage; without it, `statusUpdatedAt` plus
`CACHE_TTL`. Cold greys a session everywhere: tab bar, board, LEADER+; picker, cc-fleet.
`cc-fleet --stale` and `--reap` stay on hours since Jacob's last prompt, because closing a
pane is a different question from what resuming it costs. A transcript's mtime is not this
clock: transcripts are appended long after the last exchange, and by it every session looks
warm.

## WSL Codex

`~/.codex/fleet/records/<sid>.json` holds the native UUID, launch name, pane,
foreground PID and process start tick, worktree, hook status, bounded visible
history, rollout offset and latest context sample. `live/<pane>.json` is the
registry projection with path, usage [integer percent, effective window, exact
tokens], sample epoch, source, model, role, token thresholds, effort, approvals reviewer and the last
attempt count. Never use a raw attempt count without a matching window.
Older projections lack these fields. The thread record keeps the verified
rollout offset and last native measurement across resumes. cc-roster checks process identity and the existing pane map.
The hook also writes the standard state and context files. SessionStart uses
`done` with detail `start` so the picker can distinguish startup from Stop.
For a registered Codex UUID the hook publishes the pane file after the live
record under the same lock. Lua prefers a matching hook at or after the
digest row's status second, including a same-second Stop. Codex digest rows add
provider, name and cwd after the five standard fields. `cache/fleet-live` under
.claude is the merged roster with former names for read-only sandbox discovery.
The usual digest retains raw registry state for Lua's hook merge.

Under the Codex fleet directory, `notes/<sid>` is the current note, `last/<sid>`
the board line and `checkpoints/<sid>.md` the working checkpoint. A separate
`.before.md` survives compaction. `briefs/<token>.md` and `transfers/<sid>`
record a transfer and its receipt. The latter stores dispatch state, token,
source identities and clocks, worktree and intended receiver. `state` is
`dispatching`, `pending`, `accepted`, `uncertain` or `refused` (nothing started).
`launch` exists only for an SSH capacity refusal: `result` `ssh-session-refused`,
`waiting`, and `started: false` once refused. Writes use private
temporary files and replacement under a lock. These files can contain private
project text and persist locally until removed. See docs/codex.md for recovery.

`claude-stop/<sid>` holds a busy Claude leader's explicit request for one
fresh successor, with the source roster row, launch options and creation
time. The resident pane hook cancels it on other edges or consumes it by
renaming to `<sid>.<hook-pid>` at clean Stop. The detached dispatcher removes
that file, checks age and identity and uses the normal named reservation.
The request grants no ownership. Coordinator reservations carry
`coordinator: true` for receiver registration checks. See
[self-handover](../../docs/notes/wezterm-self-handover.md).

For a new Codex receiver, `inherited` holds the launch transfer token.
The receiver's UUID record binds `claimPrompt` to a prompt timestamp until
Stop, Interrupt, SessionEnd or a new SessionStart. On a change of pane,
`claimPane` preserves the launch pane only for a warm native resume in
the same directory. A null value with `claimRejected` set prevents recovery.
For older null records, only a case-only alias proven by filesystem
identity, the native resume process, and a unique warm launch row in
`fleet/restore/<run>.tsv` can supply the missing pane. This read-only
check leaves the record untouched. The pending reservation keeps the
original pane until an explicit claim is
accepted. The receipt then records the receiver UUID and current pane.

The optional `work` object in the UUID record holds the last explicit worker
report, with `state` (open, paused, blocked or done) and `text` (up to 1000
characters). `cc-codex work` writes it under the thread lock and refreshes
the checkpoint. Interrupt and a change of starting directory pause an open
report. The checkpoint and recovery guidance include the report. Status
shows only the state. A Stop alert can flag open work. This field has no
effect on routing, turn state, ownership, continuation or wake eligibility.

Claude gathers use matching `.receiver` and `.confirmed` UUIDs before closure.
Queued switches append a fifth boolean for an explicit warmth override.
Restore rows reserve account `codex` for Codex threads. A restore reservation
`.resuming-<sid>` is cleared on a verified live save or an explicit named retry.

The digest also carries Linux display comments. `#picker` fields are pane,
interactive or exec, launch name, directory basename, PID and start tick.
`#topic` carries a registered Codex UUID and its one-line display title.
Both come from `topics()` (fleet/topics.py): `~/.codex/fleet/titles/<sid>`, one line
the hook's first UserPromptSubmit has luna write from the task or inherited brief, else
the latest complete `id`, `thread_name` entry in `~/.codex/session_index.jsonl`. A
second index row for the id is a `/rename` and beats the title file. Neither has
authority over addresses.
The optional cc-codex footer uses the native displayed thread's snapshot
and reads live projections, pins, notes and symbolic Git HEAD. It never
writes context or registration state.
`#inactive` fields are pane and last session UUID, including abandoned Claude hook records. The picker reads them
separately from the session table. They do not populate fleet-live.

Project coordination uses `docs/notes/.fleet-coordinator.json`, locked on
the notes directory. It holds worktree, workspace, lead UUID, goal, brief
path, updates and tasks by ID. Each task stores its owner, TEAM scope, work,
attempt, delivery state, worker identity and history. The readable projection
is `docs/notes/<role>/fleet-status.md`. The accepted transfer chain authorises
leadership succession. A plan ID changes on reconciliation. Report and
collection clocks are milliseconds. An independent check reserves `checking`
and shares a lock on the readable projection directory with its child.
The optional wake record stores leader UUID, session start, prompt clock,
event list, epoch and delivery state. An uncertain delivery needs explicit
reconciliation. Open decisions are keyed separately from worker reports.
A Codex record's `lastAt` is the Stop timestamp in milliseconds. Without
fresh Stop evidence the coordinator cannot collect an old reply.
See docs/coordinator.md.

The coordinator ledger also holds leader steps with a stable key, revision,
state, next action or evidence and native continuation preference. A private
`~/.codex/fleet/continuations/<sid>` ticket binds one authorised Stop request
to a step revision, worktree, session start and prompt time. The hook
consumes it once. Native observation keeps its offset in memory and writes
no registry, pane, cache or routing information.

The Linux picker digest adds `#codex-mode`, pane and launch mode for
interactive Codex processes. Only global options are inspected. A default
launch may use a shared server. This hint never identifies a native thread
or authorises sending to it.
