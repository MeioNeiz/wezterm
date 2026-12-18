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
<HH:MM> [stop]` lifts the 7d ones there from then to the weekly reset, but for its own stop; 5h caps hold. `<name|*> <folder|*> fallback <account>` moves a session there
at a cap. **`cache/limits/<acct>-<win>-<reset>-<level>`** marks a toast sent, once a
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
    `shell` from the Stop second until the watch ended)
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
  every render; the rate fields are only its own memo for `cache/rate-limits`. Claude hands these to the
  statusLine and nowhere else: not the registry, and a transcript has tokens but not the
  window to divide by. Readers: cc-board, cc-fleet, cc-handover, wz, wezterm.lua, kev-mcp
  stop-asks (field 1), cc-context-nag (fields 1-2: tokens = pct x window). Old files have
  three fields. cc-board can also scrape the visible statusLine, which needs the pane on
  screen
- **`cache/context-nag/<sid>`** one number, the last threshold (thousands of tokens) the
  context nag told this session about, so each is said once. cc-context-nag only.
  `<sid>.typed` epoch of Jacob's last prompt there (its `prompt` mode; 10 min = attended,
  hand over with `--keep`); 0 after a cc-spawn prompt (CC_SPAWN_PROMPT), which is not his.
  Also read by cc-handover --keep, which closes the source 10 min after it
- **`cache/rate-limits`** `epoch, 5h_pct, 5h_resets, 7d_pct, 7d_resets, spend`, for
  `~/.claude`'s login; **`rate-limits-<name>`** the same for each other account
  (cc-account), the statusLine picking by its `CLAUDE_CONFIG_DIR`. `rate-limits.<pid>` is a
  write in progress, skipped. A `rate_limit` record does not say whose account died, so a
  reader takes the earliest reset of any file that fits it. The payload does not name the
  account, so a statusLine writes when
  its figures changed since its own last render (a new response), else at most every 5s
  refreshes the epoch only if it agrees with the file: an idle pane re-renders its last
  response's, maybe another login's. Never merge on "later reset wins": another account's
  window can reset later and sticks. One other writer: `cc-limits.sh failed`, when a turn
  dies on the usage limit, writes that window as 100 with the server's reset
  (`rate_limit_info.resetsAt`), the rest kept. A statusLine overwrites it only with a
  newer response's figures, as it does any other.
  Right status: `5h N% HH:MM`, hidden once 10 minutes old or past its reset; `▲ out
  <when>` once a window is 10 points ahead of an even burn (not in its first tenth) or,
  from 75%, on any burn that runs out before the reset; red when that is under a quarter
  of the window away; the 7d figure only then or past 75%
- **`cache/privacy-dots`** `time\tkind app, ...` by cc-privacy, one line per change in
  what holds the privacy dot or location, ignored apps left out; empty field is nothing on.
  Appended forever (a few lines a day). Reader: `cc-privacy`
- **`cache/fleet-digest`** `#<epoch>`, then `pane, sid, status, waitingFor, seen_ms` per
  pane with a live session. `cc-roster --digest` writes it whole and renames it; wezterm.lua
  asks for one when it is over 5s old. It is how the registry reaches Lua, which cannot
  afford a jq over 38 files a second; the epoch is inside because Lua has no stat
- **`cache/share-snap`** Windows only. `#<pid> <tick> <ticks>`, then per file
  `\x01<path under ~/.claude>\x02<bytes>`: every file in wezterm-state/, wezterm-sessions/,
  cache/context/, plus fleet-digest, notes.tsv, succession. `bin/cc-share-snap` (perl, one
  copy by flock on `share-snap.lock`) rewrites it every 0.5s for 30 min; wezterm.lua starts
  it and serves those paths from it while the counter moves, so up to ~1.5s stale
- **`fleet/restore/<run>.tsv`** `#<saved epoch>`, then `sid, name, account, workspace, pane,
  cwd, cold_at, state, last reply` per roster session with a pane, `-` when absent. A run is
  one GUI process (wezterm.lua `GLOBAL.run_id`); every workspace save rewrites its run's
  file through `cc-restore --save`, handing it the pane -> workspace map. **`current`** the
  running run, written at gui-startup (`--mark`) and by each save, so the newest other run
  is what the last shutdown left. Reader: `cc-restore`. Pruned after 8 days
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
  renamed in; Lua drains by name every 0.1s. `jump\t<pane>` is a toast click, run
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
- **`cache/titles/<sid>`** `mtime\x1fchecked_at\x1ftitle`, cc-peers' memo. `checked_at`
  of `sl` means the statusLine wrote it from `session_name` and it needs no transcript read.
  `cache/fleet-rows` cc-fleet's rows, 8s. `cache/jobs-seen/<id>`, `cache/job-rows`
- **`cache/statusline/<sid>.line`** the statusLine's own: the payload key, epoch, then the
  line's pieces before fitting (key starts `v2`; bump it when the layout changes). A 2s refreshInterval render with the same payload only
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
