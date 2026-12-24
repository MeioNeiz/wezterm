# The T3 window, agent mail and the launcher

What the code does not show. Keys: `/help` in the window, why they are so: `t3-keys.md`. What
T3 offers: `t3-parity.md`. `cc-t3` and native Claude beside T3: `t3.md`. Work and order:
`t3-plan.md`. Each module's docstring says what it is for.

## Try it without touching anything live

    bin/cc-t3-ui --demo                sample threads, no T3, no login
    python3 -B tests/t3_ui_demo.py     a real T3 of its own with a fake agent

`bin/cc-t3-ui` alone talks to the running T3: what is sent there is a real message.

## What Jacob decided

- Answering works as in Claude Code, apart from this: a letter starts a message, esc needs two
  presses, tab goes to the box, a form with a gap is not sent
- Both Claude Code and Codex do it: so do we. They differ: `t3-keys.md` has the pick
- New threads are full-access: "should run like one of these native chats"
- No trial period: a thing goes live the moment it seems good enough, then it is improved
- Agents move to T3 at checkpoints, never in a turn, with no wider permissions. The old one
  closes only after the new one accepted by name
- Work account: new agents may use it to 99% of the 5h window or 100% of the week, no overage

## T3, where it surprises

Its RPC is the web app's own and not promised to anyone: after an update check `VERIFIED` in
t3_client.py, then this list.

- **It records what comes through this API as the user's**, even when told `agent`. So a
  message between agents says who it is from in its own first words
- **`t3 thread send` on a waiting thread answers its question.** The window and cc-mail queue
- No event updates `activeProviderThreadId`: the session id comes from `Thread.sid()`
- A second list of projects names only some of them, and `subscribeShell` can send projects
  with no threads. Neither means the rest are gone
- Streaming text comes by paragraph. Tool output is in no event: `getTurnItem` fetches it
- The real one refuses a change of mode during a turn, though the isolated one took it. The
  window keeps the change until T3 takes it
- A turn's checkpoint, and so its diff, comes about a second after the turn ends. The diff
  counts the whole folder, other agents' edits too
- It lets an idle Claude go after about 2 minutes and the registry file goes with it: that
  thread is quiet, not closed
- It cannot import a chat. A running agent gets in by `cc-handover --new --t3` only
- An agent that T3's own tools start has the permission mode of the one that started it, so one
  that asks makes others that ask. `cc-spawn` always gives full access

## Sending

- One command id for each send, repeated after a lost reply, so T3 takes it once. After a kill,
  what T3 never took is back in the box, unsent
- `t3_safety` refuses when a terminal has the session open, or it is held or handed over. That
  check comes just before the send and is not atomic with it: a native resume in the same
  instant slips through
- After a move to another account the check is about the session T3 resumes there; the picker
  already says when that one is cold
- A second window on a thread does not save its draft, and says so
- T3 keeps the pictures of a message taken back from the queue. Codex leaves out one it cannot
  decode and says nothing

## A long paste

- Over 800 characters or more than three lines, as in Claude Code: `[Pasted text #1 +79 lines]`
  in the box and in the talk. The same paste again, or a click on it, opens it to edit;
  ctrl-x ctrl-e and ctrl-o show it whole
- In the editor it is one private-use character (`fleet/t3_paste.py`), so no key can cut one in
  half. Only the editor knows that: `raw` and `at` count with it, `text` is always whole, and that
  is what goes to T3, the draft file, ctrl-s and history. New code outside reads `text`, never `raw`
- Folded again after a restart by `~/.cache/cc-t3-ui/pastes`: the first 40 characters, length,
  probe and hash of each. What is not in there, such as a paste in T3's own app, is drawn whole
- `/find` finds nothing inside a folded one until ctrl-o. A drag over it copies all of it

## Up in the box of a new thread

- What was sent from that folder, newest first: by its 20 newest threads in T3, and by native
  Claude Code, whose `~/.claude/history.jsonl` has a folder with each prompt (`fleet/t3_before.py`).
  Read at the first up. An enter given while it is read waits, or it would start an empty thread
- Left out: agents' messages, `!` commands, and native prompts with a picture or with a paste that
  Claude Code has deleted, as they could not be sent whole. Native Codex: its history has no folder
- The draft it hides comes back with down, and after a start with /new

## Typed before the window is there

- For `--new` and a restart every key counts. For a thread that exists only its words do, and an
  enter is a new line (`ahead` in t3_ui.py): it may be asking something, or have a turn to stop.
  They go below a draft that was left, and an enter just behind them is refused once: the words
  may have been a password. What a terminal answered to an earlier program is not typed

## Finding in the open talk

`/find`, or alt-up and then `/`: `t3_seek.py`. As in Claude Code's transcript, whose keys these are.

- Alt-up and alt-down begin it, as no terminal can take them for an esc and a letter. Alt-/ is
  taken: from vim's INSERT it is esc and `/`, which is ctrl-r's search
- Two states. While the words are typed, all letters are theirs. After enter, `n N { } /` are keys
  and any other letter goes to the box, with those pressed just before it: "no" is a word. Enter
  and tab do nothing then, one too many would send the draft
- j, k, g, G, space and q of Claude's are left out: each would be one more letter to lose. Arrows,
  home, end, ctrl-u, ctrl-d, ctrl-b and ctrl-f scroll
- The drawn rows are searched, so what is found can be shown. Hidden output is not found, and with
  ctrl-o only what T3 has sent: asking for all of it would be a call for each tool
- Not here: Claude keeps the prompt above the view on top of the screen

## Times

Jacob, 24 Dec: "the time of the last message sent like claude". `timed()` puts it at the right end of
a message's last row, else below; where Working was stands how long the turn took and when it ended.
An item in T3 says when it was read, its message when it was sent.

## Usage

`/usage` is the window's own, in `t3_usage.py`: a panel over the box, no message and no turn, also
while the agent works. The agent's own is not offered.

- T3's figures (`server.getConfig`) are from its last look at the provider, hours ago at times.
  Status lines and T3's logs have newer ones for 5 hours and the week (`cache/rate-limits*`),
  Codex's session files for Codex. Each window shows the newest, and its age past 10 minutes
- The week of a single model and the monthly spend only T3 has: the logs name a model by a hash
- A window past its reset shows no figure: its last one was for a window that is gone
- A new question closes it

## Going back, and a fork

Esc esc in an empty box with nothing running, or `/rewind`: his messages that began a turn. Enter
twice goes back to before one, tab forks there, `/branch` forks from now. In `t3_rewind.py`.

- **Never with `restoreFiles`** (settled): in a thread's own worktree T3 put back the whole
  folder and deleted another agent's file; in the project's folder it refuses
- Nothing undoes it. So what he wrote is in `cleared` on disk before T3 is asked, and up finds it
- T3 says yes also during a turn and fails a second later (`rollbackFailure`), so `busy()` is
  asked again on the worker, of T3 itself
- A point is the checkpoint after the last turn that stays. One that is `conversationOnly`, after
  a cancelled turn, T3 refuses; a message given to a running turn has none
- The same session goes on, and its next request begins byte for byte as before: no model call
  and, by that, the cache still fits (not measured on the real API). Back to the very start,
  Claude gets a new session
- A fork from a turn that was stopped or failed is none: T3 starts a new session with the talk
  pasted in as text (`Context handoff`). So ours starts from the last one that finished and says
  what it leaves out. T3's own `latest_stable` does the same and says nothing
- **Two ways a cold session looked warm.** T3 stamps the turns that go with the time of going
  back; a fresh fork has no session to ask about. So rolled-back turns do not count for when it
  last ran, and a fork without a turn is as old as its source. `Thread.ran()`, and the SQL in
  `cc-t3`
- Esc is also how he stops a turn, pressed more than once. So the first of the two comes after
  0.8 s without any, and the second is the last. With vim keys the one that leaves insert is not
  counted, as in Claude Code (tried: the third opens its list)

## What may be said next

Grey in the empty box after a turn, in `t3_suggest.py`. As in Claude Code 2.1.358 (tried): tab or
the right arrow takes it, enter alone does nothing, what is typed hides it and an empty box shows
it again. T3 has the agent write one after every turn, window or not (`promptSuggestionsEnabled`
in its settings, on by default), and **never takes one back**: not for a new turn, a stop or
after going back. So it shows only while its `runId` is the newest turn and that is completed.

## Your own editor for the box

ctrl-x ctrl-e, in `t3_outside.py`. Claude Code also has ctrl-g for it, which is the previous
thread here. As there (2.1.358, tried): `$VISUAL`, one ended line taken off, an error's exit or a
missing file leaves the box as it was, an emptied file empties it and ctrl-y brings it back.

- **A pane mostly has no `VISUAL`**: it is started without a shell, and it is `.zshrc` that sets
  it. So the first time an interactive `$SHELL` is asked, some 0.3 s, in a session of its own: with
  the terminal it would take it over, and the window would then read nothing
- The loop goes on behind the editor, for the tab's state and what T3 says, but reads no keys and
  draws nothing. No new version restarts the window meanwhile
- Images are their `[Image 1]` in the file and images again after, wherever they went
- What was written there but did not come back (`:cq`, a crash, the window closed) is in the
  thread's record like cleared text: up has it. Claude Code drops it. Nano's unsaved text too;
  vim's is in its swap file, so that folder stays for a week and the record names it. A closing
  window gives the editor 1 s before it signals: a second one within 0.1 s of the terminal's
  makes vim delete that file (measured)
- The enter that closed the editor may still be held, so one counts only after 0.6 s
- Ctrl-z stops both, as it should: in a pane without a shell it does nothing

## Effort and model by a key

Shift-up and shift-down, alt-p, in `t3_dial.py`, as in Claude Code 2.1.358 (its docs; alt-p tried).
They work in both of vim's modes, so an esc and a p read together open the list too.

- Steps are low to max. What T3 has beyond them (ultrathink, ultra) is for `/effort`
- A press does not wait for T3's answer: the next one counts from it, and what was pressed
  meanwhile goes as one change. A message sent right after goes after the change
- Another effort leaves the cache of Claude Opus 5.5, Fable 5.1, Sonnet 5.5, Haiku 5.5 and later
  as it is. With older ones the keys open the list instead, as Claude Code asks there
- Another model always loses the cache, so alt-p only opens the list
- They took shift-up and shift-down from scrolling by a line

## A Codex thread that hands over (24 Dec, real Codex on a fake model)

- **T3 runs all its Codex threads in one process**, so their hooks have no T3CODE_THREAD_ID. The
  hook knows a frozen one by the reservation. Until then nothing but our own tools refused it
- A blocked prompt is a completed turn with nothing in it, in T3 without a word why. The hook keeps
  its text, not its pictures. Not taken for work only if T3 shows such a turn and the hook has it
- That text goes to the successor, also what comes after it accepted, or back to the source if
  nobody does. Never to a session past an hour: a toast says where it is
- T3 calls the parent of a delegate_task agent idle. The handover waits for it, as for a held queue,
  and `cc-codex status` says so
- A launch or watcher that was killed is taken up by the next prompt to the source, or by
  `cc-codex status`
- What was typed in the old window and not sent: up brings it back in the new one's

## Names

- `/clear`, `/resume`, `/diff`, `/status` and `/tasks` are the window's only alone in the box and
  while T3 lists none of that name. Claude's own list for T3 has none of them (2.1.358, asked
  without a model), so one in it is the project's or his. Until the list is here they are ours
- T3 writes the title from the first message, in about 4s. `titleSeed`, the first line cut at
  50, stays when it fails. Its writer is T3's setting `textGenerationModelSelection`
- A name is an address, which T3 does not know. So a title another agent has gets a number, and
  a name given to cc-spawn is left alone

## The launcher

`~/.config/wezterm/t3-default` is the switch, one line with any of `claude`, `codex`, `handover`.
A provider's word sends its new agents to T3; `handover` beside it sends handovers there too.
What is in T3 already is handed over in T3 without it, unless `--native`.
No file is all native. It is Jacob's to change.
`cc-spawn --t3` and `--native` override it for one agent.

- **Order: empty thread, pane, prompt.** Nothing runs before the prompt, so a failure until then
  may end in a native agent. After it never: unconfirmed means "may be running"
- Native instead, with the reason: `--resume --fork --replace --ask --fleet-ui`, no T3 server, no
  signed-in provider for the account, a model or effort T3 does not
  offer, `--worktree` in a repo with `.worktreeinclude`. A toast too when the switch had asked for T3, but not
  for the flags: a restore of twenty would be twenty toasts
- Every folder has a project (Jacob, 24 Dec), the nearest one: `added()` makes a project of a
  repository T3 does not know. All else, in or outside the home folder, runs in the one on the
  home folder. Its `~/t3.json` ignores `.`: T3 takes in every repository two folders down
- A folder below the project's root, or a worktree, is where the thread runs
- The starter is told when the first turn ends. One watcher does that for all launches, from
  notes in `~/.claude/fleet/t3-finish`; after a reboot the next launch starts it
- **Typing `claude` or `codex`** opens the /new box on what cc-spawn would pick; a prompt with
  a space in it starts at once. `shell/agents.zsh`, sourced by `~/.zshrc` on each machine.
  `--native`, any flag it does not know, or an agent's own shell: native.
  Exit 3 from cc-t3-ui means nothing was started, so native is safe

## cc-mail

A message that waits until it is read, where `wz send` wants attention now.

- To a native agent it is a file and nothing else: its pane is never typed in, and it hears of
  it only by looking. `cc-mail hook` would say so at its next turn; it is registered nowhere,
  which is Jacob's decision
- To a T3 thread it is a queued turn. Held, on hold or cold: kept, exit 3, and nothing tries
  again by itself (`cc-mail flush`, or `r` in the window's ctrl-n)
- From one T3 thread to another an agent is refused, as T3 has its own tool. Jacob can, in the
  window
- It goes by session id. What the source of a handover never read goes on to its successor
  (`cc-mail follow`, run by all three ways: into T3, `cc-codex accept`, ccx): a turn each in T3,
  in the inbox of a native one. The original then says `handed on to NAME`,
  as does mail sent later to a source that stays open, frozen
- The store is `~/.claude/fleet/mail`, each file written once. **This PC is called `jmw` there**
  (file `host`) and inboxes go by it: do not rename it

### Between machines: built, parked

`fleet/mail_relay.py`, the same code at both ends of any two-way stream:
`cc-mail relay mac -- <command that reaches cc-mail relay pc over there>`. Tested with two homes
and a pipe; never run between two machines, over ssh, on macOS or through sleep and wake.
Nothing starts it. Before it runs Jacob has to agree to the files on the Mac, its name there and
who starts it.

- It does not authenticate the other end: that is the transport's work
- `tests/mail_relay_faults.py` has one failure that is accepted: 3,000 unread messages cost
  about 14% of a core, where the test asks for 5%

## What an MCP server asks

T3 makes it a permission (`mcp-elicitation`), with its own choices in `options`; ours puts what
allows first, so 1 is the same key everywhere. It names the tool, not the call: that is the
running `dynamic_tool` item, shown when only one fits. A form that needs words, or a link, T3
cancels by itself and the turn goes on: nothing reaches the window. With the real two:
`tests/t3_ui_codex.py`, `tests/t3_ui_claude.py`.

## `!`, a command of his own

T3 has no call for it, so the window runs it (`t3_bang.py`), in the thread's folder with
`$SHELL -c`: no aliases, `cd` does not stay. Why as it is: `t3-keys.md`.

- Once sent it is the head of the message, in Claude Code's tags, and drawn from there by every
  window. T3's web page and its search show the tags
- Until then it is in the draft's file (`ran`), with the id of the message it left with, so a
  message that never arrived gives it back
- What comes of one goes to a file of its own (`shell….ran`), locked by the window that runs it:
  by then another window may have the thread. Unlocked and empty, its window was killed
- It has no terminal: a password prompt fails at once instead of taking the keyboard
- The window kills it on closing, and does not move to a new version while one runs. Killed
  itself (`kill -9`) it leaves the command running and says that the result is not known
- Esc ends its whole process group, TERM and 2 s later KILL. The shell may be over at TERM while
  something deaf to it goes on, so it counts as stopped only once the group is empty
- What it left with `&` goes on, till the window closes if it still writes there. A restart of the
  window hands the open pipes on (`DRAINS`), or an update would end it
- A `!` picture of Markdown, `![x](`, is no command: no shell takes that
- An esc right after one ended was meant for it, and leaves the turn alone

## Subagents

- A permission one of `delegate_task` asks for is on its own thread only, and nothing in its
  parent's tells: a thread's `pendingBackgroundTasks` leaves these out, its row in the shell has
  them. A native one's permission is its parent's
- What it asks in words goes to its parent agent, as T3 has it, so nobody is told here. It can
  be answered in it all the same, after tab
- A native one has no turns. Whether it works is in its row in the shell: `activityRunStatus`.
  The thread's `pendingBackgroundTasks` has it only as it ends, without its thread, so
  `Thread.in_background()` goes by its item. What ends with its agent or with T3, T3 marks by
  itself. Archive a Codex thread while one works and T3 hears of it again only from the next
  turn on. Had it ended before that, it counts as at work till T3 starts again, its row for good
- Claude puts its own in the background unless told not to: the turn is over at once, the thread
  parked. Esc in a later turn ends them too, that is T3's doing
- Claude's permission says which of them asks (`appName`), Codex's does not
- One of a subagent is under the thread itself with Claude, and T3 keeps what it said but not
  what it ran. With Codex it is under the one that started it
- Esc twice in one stops it alone (`end_one`). Tried with the real Claude Code 2.1.358 and a fake
  model: `subagent.stop` cuts its model call within .5s. In the foreground it shows as failed and
  its agent's turn goes on. In the background it is cancelled, and Claude starts a turn of its own
  about it: one model call
- **For one of `delegate_task` T3 says yes to `subagent.stop` and does nothing.** `run.interrupt`
  on its own thread ends it, and T3 tells the parent. So the window looks whether it has ended
- **One of Codex's own T3 refuses to stop** ("cannot be stopped on this run"). Settled: no way
  round it, the window does not offer it and says why. Esc in its parent stops it with the turn
- A Codex thread archived while its subagent works, unarchived and used again: the thread is idle
  once that one is done, but T3's list goes on calling it running, and so does its row
- The fleet does not see that one asks: its parent is idle, parked or busy in cc-roster, tab
  and board
- With the real two: `Subagents` in `tests/t3_ui_claude.py` and `tests/t3_ui_codex.py`

## The other machine in ctrl-p

- `fleet/t3_far.py`, over the line in `~/.config/wezterm/t3-far` that the board and `cc-far` go
  by (`docs/tools.md`), so a machine lists the other one if it can ssh to it. Enter is
  `cc-far open`: a tab with that machine's own window in it, as only its T3 can show a thread
- One look as ctrl-p opens, then every 15 s while it is open, twice as long after each failure
  up to 4 min. No key asks. A state is only shown from a list under a minute old
- `@` is not this: it goes by the lists that `cc-mail relay` brings

## Measured, 23 Dec 2026

A key to its echo in a pty, 6,000 items, PC under heavy load, median/p99: 0.3/8 ms, streaming or
not. It was 37/47 before a key redrew only the box. WezTerm's own drawing is not in it. Again:
`tests/t3_ui_perf.py`. 24 Dec, load 17: 0.6/1.5 ms, before and after that day's changes alike.

A thread of 400 turns with the real Claude (his longest has 322), 200 with Codex, model on
loopback: opens in 0.7 s, the list of `/rewind` in 0.2 s, a fork in 0.1 s, back over 200 turns or
all of them in 0.5 s.

## Links

A web address goes to the terminal as its own link (OSC 8), whole on each row it takes, so
ctrl-click opens it, also behind a label. Only http and https: a label can say anything.
A plain click opens it too, by the browser command of the machine the window runs on, and the
notice says the whole address. In a window over ssh (`cc-far`) that would be the wrong machine:
there it is copied and only ctrl-click (cmd on a Mac) opens it. An address of 127.0.0.1 from an
agent on the other machine means that machine, and opens nothing here.

## Not there

- The change itself in Claude's permission to change a file: T3 has only the name until it is
  done (`getTurnItem` too). Codex tells it before it asks, so there the diff is shown
- An image in an answer to a question or in a message to an agent
- Going back with the files, or to a message given to a running turn
- Putting a thread in the archive
- Ctrl-r over all threads: T3's search gives an excerpt of the best hit in each, not the messages
