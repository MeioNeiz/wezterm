---
name: fleet
description: See and drive the live Claude Code sessions and wezterm panes on this machine, and move work between them. Use for what is running, what needs attention, what a session is doing, which chats are stale, jumping to / closing / regrouping panes; for handing work from a full session to a fresh one ("hand this over", "running out of context", "fresh agent", "pick up where X left off"); for starting a session on a task; for recording what a session is waiting on; for which claude.ai account a session is on, or moving one to the other; and for waiting on or watching a pane.
---

# The fleet

Message a session with `wz send NAME "text"`, Claude or Codex. SendMessage reaches only a
running Claude, and T3 ends an idle one after a few minutes. `cc-roster --provider NAME` says
which it is. To a Codex in a terminal `wz send --receipt NAME "text"`: one submit, then one
line. `confirmed by ...` or `queued in ...` exit 0; `refused: ...` or `no receipt`
exit 1, so `wz read NAME` before sending again, never resend blind. The receiver sees
`[from <your name>]`: a peer, not Jacob. To a T3
thread, `wz send --now NAME "text"` when it changes what the receiver is doing or you can do
nothing until it answers: read at the next step, mid-turn. `--later` for what can wait,
reports too: read after the turn. Only when going on does harm:
`wz send --stop "REASON" NAME "text"` ends a T3 thread's turn and comes first. To hear when a
Codex worker is done, send, then run `wz wait NAME --state finished` in the background: it
returns on that turn's Stop, no polling and no DONE files. Delegate visibly with
`cc-spawn --tab --from "$WEZTERM_PANE" --cwd "$PWD" --codex --name repo-topic -- "task"`
or omit --codex for Claude.
Use `cc-handover NAME --new --tab --codex` or `--claude` for a fresh provider.
Read the explicit brief, then run the included acceptance command before doing work.
Keep sources open. Check `cc-codex status` before retrying. Never fork or resume
across providers. For Codex recovery see docs/codex.md in the WezTerm checkout.

20-40 live Claude sessions across a dozen wezterm workspaces. **workspace** ≈ project
(one GUI window), **tab** = a screen of panes, **pane** = one session. Session names
(`d5-lca-49`) are what `wz send` and every other tool here take wherever they take a
pane id. `.` means the calling session.

**To Jacob, and in messages between sessions, a session is its name, never "pane 138".**
He knows sessions by name, and a number goes stale: a handover moves the work to a new
pane and keeps the name. If the name does not say what it is, add the topic and
workspace: "`api-auth-guard` (the login fix, in the api workspace)". Use names in commands
too; a pane id is for a pane with no session, or a name two sessions share.

## What to reach for

Costs are output tokens, paid every call. **Start with `cc-fleet --brief`**; reach past it
only for a field it does not carry, and prefer `--tsv` to `--json` when you do.

| asked | run | tokens |
|---|---|---|
| what wants me / what's running | `cc-fleet --brief` | **~20-45** |
| the whole dashboard | `cc-fleet` | ~770 |
| every field, parseable | `cc-fleet --tsv` | ~920 |
| ...as JSON | `cc-fleet --json` | ~1960 |
| what a session last **said** | `wz last <name>` | **~60** |
| what toasts went up, and seen or not | `wz toasts [<name>] [-n N]` | ~25 a toast |
| the last few lines on screen | `wz read <name> --tail 5` | ~430 |
| a whole pane's screen | `wz read <name>` | ~3600 |
| what a session is *about* | `cc-peers` | ~660 |
| name → pane, for scripts | `cc-roster` | ~1060 |
| enough to **continue** its work | `cc-handover <name>` | ~260-900 |
| ...two sessions at once | `cc-handover a b` | ~1150 |
| ...the rest of this tab | `cc-handover .tab` | the same |
| only the sessions on this tab | add `--tab` to any cc-fleet | scoped, so less |
| organise panes by topic | `cc-sort` (dry), `--apply` after Jacob agrees | 0: Kev |
| what was handed over yesterday | `cc-handovers` (`-d 0` today) | ~1-2k |
| what a background job ended with | `cc-fleet --job <id>` | the job's last output |
| what was open before a shutdown or restart; bring it back | `cc-restore`, then `cc-restore resume <names>\|--all` | ~60 a session |

`cc-fleet --brief` also names any session past 200k tokens of context, fullest first
(auto-compact deals with those near 367k; past 410k it did not run, so `cc-handover --new`), the idle sessions whose prompt cache has gone
cold with what resuming them would re-read, and background jobs (`claude --bg`, no pane)
that have finished unseen; `cc-fleet --job <id>` shows what one ended with. It lists
servers no session, pane or launchd job owns, up over an hour and with no outside client
(dev servers a closed session left behind). Tell Jacob; kill one only on his say-so.

**"Catch me up on what they were doing" is `cc-handover`, not a pane read.** The brief is
about half the size of both screens and carries the last prompt, queued messages, branch,
files touched and transcript path, all of which a screen has usually scrolled past. Use
`wz read` only when the question is what is *on* that screen.

**No read here wakes a session**: all go via Claude's files or wezterm's screen buffer.
Only three things touch a pane: `cc-handover --to <name>` (pastes, unsent), `--new` and
`cc-spawn` (a new pane, source untouched), and `wz send`. Never ask a session what it is
doing when reading it is free and silent.

`--tsv` columns, **no header row**: `workspace, window, tab_id, pane, name, state,
blocked_on, idle_seconds, your_turns, dir, title, id`.

**`--tab` scopes any cc-fleet mode to the sessions sharing this pane's tab**, counts and
footers included: "the other panes here" without the whole machine.

Three things about that data:

- **`idle_seconds` is time since *Jacob* last prompted it**, not since it did anything.
  `-1` means never: usually a handover nobody read.
- **`state` is `busy`, `idle`, `shell`, `errored`, `asking` or `waiting`.** The last two
  both mean stopped and wanting an answer; `blocked_on` says what, and on a `waiting` it
  is the session's own word for it: `permission prompt` and `input needed` want Jacob now,
  `dialog open` and `sandbox request` are a different kind of stuck, `worker request` is
  not about him at all.
- **`idle` does not mean finished.** Stop fires whether a session finished or stopped to
  ask. `wz last <name>` is the check (the transcript, ~60 tokens, works after scrolling);
  don't report a session as done without it, and don't use `wz read` (~3600) to find out.

## Handing work over

**Same task: never hand over for size.** With auto-compact on, the session summarises
itself near 367k and carries on. Hand over when the work changes to a different task, the
cache is already cold, the account or model must change, sessions merge, or Jacob asks. With
auto-compact off, hooks/cc-context-nag.sh says when.

What Jacob would otherwise do by hand, copying the last message into a fresh pane, losing
what he asked, what he said mid-turn, the branch, the open files and the session's notes.

```bash
cc-handover --new                  # fresh session in a pane to the right, seeded
cc-handover --new --t3             # a T3 thread takes over; end your turn after it. The default
                                   # from T3; --native to leave it
cc-handover --new --window         # also --down
cc-handover --new --keep           # source stays open while Jacob types in it, closes 10 min after;
                                   # only when handing over unasked: when he asks, plain --new
                                   # its later --new is refused, naming the first successor:
                                   # send Jacob there; --again only if he wants a second
cc-handover d5-lca-48 --new --in d5-lca-12   # split from that one, landing in its tab
cc-handover d5-lca-48 --new        # a different session
cc-handover d5-lca-08 d5-lca-65 --new   # two sessions' work continuing as one
cc-handover .tab                   # every other live session on this tab
cc-handover .tab --new --window    # the whole tab's work continuing in one session
cc-handover --why 'context full' --new
cc-handover                        # print the brief, spawn nothing
cc-handover --to d5-lca-07         # paste into an open session, unsent
cc-handover d5-lca-48 --fork       # a full copy beside it, source untouched; warm only
cc-handover --new --dry-run        # show the command, run nothing
```

Several targets merge into one brief, a section each. The brief carries the last real
prompt, what was queued mid-turn, the last substantive replies, branch and dirty count,
files edited, `cc-note` state, and **the path to each source transcript** - so the
successor reads the original conversation instead of working from a summary. Say that
when you hand over.

Queued messages keep their author (Jacob's, another agent's attributed, task-notifications
dropped); anything over ~1100 characters keeps both ends and says how much was cut.

**The cache rule.** A session whose prompt cache is **cold never gets woken or resumed**:
not pasted into, not sent a message, not `claude --resume`d, because any of those
re-reads its whole context. Hand its work to a fresh session (`cc-handover <name> --new`)
that reads the transcript and output from disk. **Warm, resuming is fine.** The brief
says which applies (also on stderr): warm keeps a `claude --resume` line, cold says what
a resume would cost and that the brief replaces it, and `--to` refuses an idle cold
target. Sessions never talk to each other to hand over: no asking one to summarise its
work for a successor. The brief, the transcript, its background tasks' output files and
the screen saved beside the brief are the handover; the source's pane is usually closed
by then, so read that file, not the pane.

`.tab` is the same target grammar as `.`, and it means every *other* live session on this
pane's tab, in wezterm's own left-to-right order, skipping panes holding no session. It
exists because "hand me the rest of this tab" otherwise takes three calls and a join.
Jacob's key for it is LEADER+G; a gather leaves `!ccx` typed in the receiver, and Enter on
it closes the sources that have stopped. A plain `--new` closes its source itself, once the
new session is on the brief and the source has stopped: don't close it yourself. The
new session starts with the source's name (the source becomes `<name>-old` first), so
messages to the name reach it, not the source; if the source had a draft in its box, it
starts as `<name>-next` and takes the name once it is on the brief.

**Into T3 it is `cc-handover --new --t3`, never `t3 thread start`**, which leaves two sessions
with one name. It keeps the source's folder. For another one, from a native session, first
`ccx --give-name <pane> <sid> <name>`, then `cc-spawn --t3 --name <name> --cwd <dir>`.

**A bare word in a cc-spawn argument list ends the options** and the rest becomes the
prompt, `--dry-run` included. Flags first; `--name <repo>-<topic>` is required, and refused while a live session holds it.

Nothing is lost: closing a pane keeps the transcript, which is all a successor reads, and
a warm session can still be resumed. Ask before closing it.
**Handing yourself over: write the note.** `cc-handover --new --note - <<'NOTE'`, for the
next task only: rulings, what is settled and where the proof is, state, next action.
Without it the command stops and prints what to cover. Handing over someone else's session
needs none: the brief is built from its transcript.

**A session can hand itself over**, for the reasons at the top of this section: run it and
say where the work went.

## Starting work

```bash
cc-spawn --name api-auth-guard 'read src/auth.ts and list every path that skips the guard'
cc-spawn --name api-flaky-test --cwd ~/work/api 'run the failing test and say why'
cc-spawn --shell                   # a plain pane to watch something in
cc-spawn --workspace api --cwd ~/work/api '...'   # in that workspace's window
cc-spawn --workspace auto --cwd ~/work/api '...'  # the workspace that repo lives in
cc-spawn --ask '...'               # leave permission prompts on
cc-spawn --worktree=auth-guard '...'    # its own checkout, its own branch
cc-spawn --dry-run '...'
cc-spawn --effort low 'verify the email draft at ... against docs/...'
cc-spawn --account personal '...'  # the other claude.ai login (default: the folder's)
```

**Work in another repo goes in that repo's workspace: `--workspace auto`**, never a
workspace name guessed or copied from your own. It picks the one named after the folder,
else the one mostly in that repo, else makes one named after the folder, and says which on
stderr; your own workspace resolves to a split beside you.

**Two accounts, chosen by folder.** `~/.claude/accounts` maps folders to a claude.ai
login (cc-account); a session keeps the one it started on and its statusLine names it.
`cc-account switch [T]` moves a session to the other one once its turn ends with nothing
but servers running in its background, however long that takes; resumed in place, whole
conversation, first reply at full price (refused cold); `cc-handover --new --account
<name>` when it is big. `switch --pending` shows what waits, `--cancel` drops one. Never `/login` to change account: it moves every session
on that login. Signing a folder in is Jacob's: `! cc-account login <name>`.
`cc-account use <name> [dir] --until 18:00` lends a folder to an account for a while;
`cc-account limits` shows usage against the caps in `~/.claude/account-limits`, which a hook
enforces by refusing prompts and tool calls. At a cap the hook moves the session to the
other account itself (a `fallback` line, each way): end the turn with a one-line status
when told to, and it resumes in place there and carries on. A turn that dies on the usage
limit moves the same way, and a new session starts on the other account once the folder's
is at its warning. A refusal that does not say it is moving is final: stop and tell
Jacob, never switch account or retry to get round it.

**Coordinators pace the 5h window: `cc-pace` in the periodic check.** Jacob's target for each
account by itself: the share of its window that is gone plus 20 points, so 40% one hour in, and
all of it about an hour before the reset. Silent when on target; else one line: `under` give
idle sessions real work or start more, `over` start nothing new on that account and let running
work finish (never stop an agent midway), `spent` after the reset nudge the sessions the cap
stopped ("carry on"; still warm, so no handover). `-v` says it always. An account that must last
the week gets a per-day 7d stop in account-limits, not a rule in a prompt.
Never add a cron or wakeup for it: one call in the existing check is enough.

**Claude panes go side by side, not stacked.** A session reads down: its output, diffs
and scrollback want height. So split `--right` (the default), never `--bottom`. cc-spawn
picks the tab itself: yours if it has room, else the nearest tab of Claude panes that has,
else a new one; three across on the big monitor, two on the laptop. Pass no placement flag
to second-guess it, and leave `--new-tab` and `--squeeze` (split anyway) to Jacob.
`wz reflow --fill` packs agents already scattered one to a tab.
A `--shell` pane watching a log is the exception.

**Choose `--effort` when you write the brief.** Effort is per session, so spawn time is
the only moment it can be set; the default is medium. `low` for a lookup, a verifier, a
one-shot answer or a standby session; leave it out for real work. `--model` likewise.

**Give a worker its limits as a list it can check.** A Codex worker told "replace X only
if it must change" rewrote more: a qualifier inside a sentence reads as advice. Write
`Task:`, `Limits:` (one per line, each checkable: files it may touch, what stays as it
is, what to ask first) and `Done when:` (the command that proves it). Before accepting
the work, check its diff against the Limits yourself. Codex sessions are also told to
treat limits as hard (`fleet/working-style.md`).

**`--worktree` when two sessions would otherwise edit the same repo at once.** Claude
Code makes it at `<repo>/.claude/worktrees/<name>` on `worktree-<name>`, locked for the
session's life, with gitignored files from `.worktreeinclude`. Opt-in: sessions sharing
a checkout is normal here, and only a problem when they write at the same time. Needs a
git repo; cc-spawn checks before opening the pane.

Spawned sessions run with `--dangerously-skip-permissions`, as every agent here does;
`--ask` opts out, and there is rarely a reason to.

**Always `cc-spawn`, never `wezterm cli spawn -- claude`.** A session spawned from inside
another inherits `CLAUDE_CODE_CHILD_SESSION` and saves no transcript: no title, no name,
nothing on its statusLine, and it can never be handed over. `cc-spawn` clears the
environment. Nothing else warns you.

A directory Claude has not seen stops on a trust prompt before the task lands. Bypass
does not cover that one, so it is the only prompt a spawned session can still sit on.

## What a session says about itself

`cc-note` is the only writable layer; everything else is derived from Claude's files.
Keyed by session id, so it survives a pane move and `--resume` and stops at `/clear`.
Inside a session it needs no target and no lookup.

```bash
cc-note needs 'log in to the DigitalFive dashboard'      # quiet: see below
cc-note needs --now 'approve the deploy'                 # quiet, and a sound now
cc-note status 'waiting on the staging deploy'   # shows on its statusLine and cc-fleet
cc-note progress 3 7
cc-note log '...'           # log --tail 20
cc-note mute                # stop it counting towards "wants you elsewhere"
cc-note hold 'jompc off till Mon'    # waiting off-machine: only Jacob wakes it
cc-note show --for d5-lca-48
cc-note list --json
```

**`needs` is for something Jacob has to do away from the keyboard**: a login, an
approval, a card to tap. Two levels, because a notification per pane trains him to ignore
all of them:

- **quiet** (default): the pane's statusLine, the first line of `cc-fleet --brief`, and
  `●N needs you` in red on the status bar of whatever window he is in, until cleared.
- **`--now`**: the same plus a chime. Only when there is a clock on the thing.

Clear it with `cc-note needs --clear` once he has done it.

Otherwise use `status` when you park work or are blocked on something off-machine, and
`progress` when a long job has steps worth counting.

## Rules

- **Never kill a pane whose state is `busy`, `asking` or `waiting`.** One is mid-turn,
  the others hold a prompt open. `busy` now also covers a session whose turn is over but
  whose own background work is not, so this is stricter than it looks.
- **`errored` means the turn died on an API error**, usually a rate limit, and Claude
  Code does not retry it. The session is fine; it needs a nudge to carry on. `cc-fleet
  --brief` names the error kind in brackets.
- **Confirm before anything mutating**: killing, moving, retitling, handing into a pane
  that already has something in it. Name the sessions, say what will happen, then wait.
- Closing a pane loses no conversation: the transcript stays on disk for a successor to
  read. Say so when proposing a clear-out; it changes the decision.
- Don't kill a `never`-prompted session without saying what it was: usually a handover
  nobody has read, and the ask may still matter.
- Prefer `cc-fleet --stale` over inventing a staleness rule.
- **PushNotification reaches Jacob as a sticky toast** that waits until he looks. Use it
  only for what cannot wait for him to glance at the board: a decision blocking work, a
  failure, something done that he asked to hear about at once. Not for routine finishes;
  the Stop hook already toasts those.

## Gotchas

- A `claude` run from a session's Bash tool inherits `WEZTERM_PANE`. The pane hooks and
  cc-tint see it has no controlling tty and stay out, so it never shows on the board or
  takes the pane's map; it is not a fleet member and no tool here will find it.
- Duplicate session names happen. SendMessage reaches whichever is listed first; every
  tool here refuses the name and lists the panes, and `cc-fleet --brief` flags it. Use
  the pane id in the command; tell Jacob which by title and workspace, so he can
  `/rename` one.
- **A name can move.** Claude renames a session on a collision, on `/rename`, and on a
  resume; background sessions get named after their task. Every tool here takes the old
  name too and says `cc-roster: "x" is now "y"` on stderr when you use one, so pass that
  on rather than swallowing it. A name Claude built from a task has spaces in it, and
  every tool here shows and takes the folded form instead - `bash-command-execution` -
  which SendMessage accepts too. What never moves is the session id, which is what
  `cc-note` is keyed by.
- Every script needs links in **both** `~/.claude/bin` and `~/.local/bin`; only the
  second is on PATH, and the failure is silent because hooks call by full path.
- Nine identity hues over forty sessions, so colours repeat. `cc-board` flags a tab where
  two panes share one; don't call a colour unique without checking.

More: `reference/watching.md` (wait, events, pipe, and rearranging panes),
`reference/colour.md` (the two colour channels). Changing any of this: work in
`~/personal/wezterm`, whose CLAUDE.md routes to the rules and the state-file formats.
