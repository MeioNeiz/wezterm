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

## Names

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
- **Typing `claude` or `codex`** in a WSL shell opens the /new box on what cc-spawn would pick;
  a prompt with a space in it starts at once. `__t3_typed` in `~/.zshrc`, copied by hand to
  the claude-config repo (`wsl/zshrc`). Any flag it does not know, or an agent's own shell: native.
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

## Subagents

- A permission one of `delegate_task` asks for is on its own thread only, and nothing in its
  parent's tells: a thread's `pendingBackgroundTasks` leaves these out, its row in the shell has
  them. A native one's permission is its parent's
- What it asks in words goes to its parent agent, as T3 has it, so nobody is told here. It can
  be answered in it all the same, after tab
- A native one has no turns. Whether it works is in its row in the shell: `activityRunStatus`
- The fleet does not see that one asks: its parent is idle or busy in cc-roster, tab and board

## Measured, 23 Dec 2026

A key to its echo in a pty, 6,000 items, PC under heavy load, median/p99: 0.3/8 ms, streaming or
not. It was 37/47 before a key redrew only the box. WezTerm's own drawing is not in it. Again:
`tests/t3_ui_perf.py`. 24 Dec, load 17: 0.6/1.5 ms, before and after that day's changes alike.

A thread of 400 turns with the real Claude (his longest has 322), 200 with Codex, model on
loopback: opens in 0.7 s, the list of `/rewind` in 0.2 s, a fork in 0.1 s, back over 200 turns or
all of them in 0.5 s.

## Not there

- The change itself in Claude's permission to change a file: T3 has only the name until it is
  done (`getTurnItem` too). Codex tells it before it asks, so there the diff is shown
- An image in an answer to a question or in a message to an agent
- Going back with the files, or to a message given to a running turn
- Putting a thread in the archive
- Stopping one subagent: T3 takes `subagent.stop`, whether it works was never seen
- Ctrl-r over all threads: T3's search gives an excerpt of the best hit in each, not the messages
