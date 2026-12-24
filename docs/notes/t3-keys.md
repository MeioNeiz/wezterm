# Composer keys: Claude Code, Codex and ours

24 Dec 2026, Claude Code 2.1.357 (Jacob's: vim mode), Codex 0.180.0, our UI as frozen that
night. The same 25 sequences typed into all three in WezTerm, no message sent to a model.
Jacob: "see what they both do in common and basically create our own better version".
Rule: what both do, we do. Where they differ, the pick is below. Ours only adds.

Same in all three: ctrl-a, home, alt-b, ctrl-left, ctrl-w, alt-backspace, ctrl-u, ctrl-k then
ctrl-y, up and down inside several lines, a recalled message then down to an empty box.

| key | Claude Code | Codex | ours then | ours to be |
|---|---|---|---|---|
| up in a one-line draft | earlier message; down gives the draft back | stays | stays | Claude's |
| up after ctrl-c cleared text | the cleared text | same | last sent message | the cleared text |
| ctrl-s | puts the draft aside | nothing seen | **sends to the running turn** | puts aside, again brings it back; steering moves |
| enter, turn running | read at the next step | same | **queued as the next turn** | read at the next step |
| ctrl-enter, turn running | sends now with the queue: a command goes to the background, a reply is cut short | not looked at | thread list, then draft put aside | Claude's |
| tab, turn running | not looked at | queues it | nothing | queues it |
| ctrl-r | searches earlier messages | same | resumes a held queue | search; resuming moves |
| `/` | list of commands | same | plain text | list, filtered as typed |
| `@` | files | files and more | agents only | files and agents in one list |
| `?` in an empty box | shortcuts | same | types ? | shortcuts |
| `!` first | shell mode | same | types ! | shell mode, run by the window |
| alt-d | deletes the next word | same | nothing | deletes it |
| ctrl-_ | undo | nothing | nothing | undo |
| drag | not tested | not tested | nothing (Jacob: "highlighting doesnt work yet") | selects and copies |
| vim mode | on for Jacob | not looked at | none | normal and insert, on from editorMode |

Listed in their own `?` screens, not pressed: Claude shift-up/down effort, alt-p model, ctrl-o
transcript, ctrl-t tasks, ctrl-g editor, ctrl-v image, shift-left select. Codex ctrl-g editor,
esc esc edits the last message, left for agents. Not settled: esc esc, Claude's `!` and `@`
lists (vim mode got in the way), Codex after up x3 and down x3 in a draft.

Order: `t3-plan.md`.

## From the live Codex tester, 24 Dec (read in the source, not tried)

- A click in the composer does not move the cursor
- A permission question shows four lines at most and a long command stays cut even when
  expanded: what is being approved must always be readable in full
- Esc while a message is still being sent may leave that message out of the hold
- Resizing may lose the reader's place; up can join a queued message to a new draft

## Enter in a running turn (Jacob, 24 Dec)

"same with writing and have the previous thing run in background like claude". The comparison
above missed it, as it sent nothing to a model; the two enter and tab rows for Claude Code and
Codex are from knowing them, not from a test.

- The UI sends `deliveryIntent: auto` and T3 picks: steer, queue (turn starting or stopping) or
  start. Not `steer_active`: that names a turn which may be over by then
- T3 queues what comes while a turn is starting, which takes real Claude seconds. The UI then
  sends `queued-message.promote-to-steer`: T3 keeps it and hands it over once the turn runs.
  Never while /compact runs: that would end the compaction
- **The background part is T3's own.** For a message with createdBy user and creationSource web
  its Claude adapter calls `backgroundTasks` on a running Bash or subagent at once (3s for
  others'). Codex has no such call: its shell tool yields by itself
- Tried on real threads, a message 4s into `sleep 40`: Haiku answered in 4s, Astra low in 2s,
  same turn. T3 0.1.18-nightly.20261222
- Ctrl-enter ("worked well in claude too") is Claude Code's `chat:sendNow`. In Claude only it
  moves a command to the background, plain enter waits; in T3 both do. WezTerm on Windows
  sends it as ctrl-x ctrl-s (`wezterm.lua`), so the UI takes that pair within a second. Ours
  cuts nothing short while any tool runs, where Claude stops one it cannot move
- Not an alt key: vim's INSERT reads esc and a letter together as esc, then the letter

## Queued messages (24 Dec)

Claude Code 2.1.357 in tmux, Haiku writing a long reply, two or more messages queued:

- Each is a sent message in grey, whole, above the spinner. Under them once `⎿  Queued ·
  ctrl+x ctrl+s to send now`. The empty box says "Press up to edit queued messages"
- Up on the first line takes back all, commands too, a line each, ahead of the draft. The
  cursor keeps its place in the draft. Enter then queues it as one. Up again: earlier messages
- Enter in an empty box does nothing. Esc stops the turn and sends the queue at once

Ours is the same, but for: rows end at a quarter of the window; enter after up is read by the
running turn, tab queues; text just cleared with ctrl-c comes before the queue; what an agent
sent or has a file stays, an image comes along; **esc holds the queue** (alt-q sends it), as it
did before.

What is on its way back is on disk before T3 is asked to let go of it (`taking` in the draft's
file). A window that ends then, or a new one, asks T3 what became of each: cancelled goes in
the box, still queued or read by the turn does not.

## A message unread when its turn is stopped (24 Dec)

Tried on Claude Code 2.1.358 in T3 with a fake model, `tests/t3_ui_claude.py`:

- Claude goes on to what waits by itself. T3 closes it, 2s later it is ended: the message is in
  the conversation, the answer is cut, a tool it began ends with 137. The next turn has it
- T3 shows it as cancelled and advises to send it again, which doubles it. Ours leaves that
  out and says `Not answered: the turn was stopped first`
- Stopped within some 40ms of enter, Claude often never gets it. T3 hands it on as history
  with the next turn

So T3's status does not say, Claude's transcript does (`t3_link.unread`, up to 2.5s, about 0.2s
as a rule). Not there: back in the box, or up finds it. **Never sent again by itself**: on a
slow machine it may be there later, and a double is worse than asking. Codex keeps no such
transcript: only what surely never started comes back, the rest is marked.

Ctrl-enter with an empty box cuts nothing if the turn already has all there is: no other turn
would follow to answer it.

## A key held down is no second press (24 Dec)

A cold session, a move to another provider and a start on another account are asked about: the
same key again does it. A key held down first repeats after .5s on Jacob's PC, then 30 times a
second, so the second press counts .6s after the question and .3s after the press before it
(`sure`).

## The order of what is typed (24 Dec)

T3 puts a message that comes as its turn ends at the end of its queue, behind later ones. So
a message is given to a turn only when it can take it (`reads_now`), else it waits its turn:

- Right after a stop. What Claude goes on with by itself is a turn in T3 for some 2s ("Background
  task completed."), and a message given to it came out behind the next one
- While a turn stops or compacts. It goes into the next turn, with those typed after it
- While a turn asks: it would be the answer. Not moved up once answered either, the next
  question may be open by then. The next enter takes it along, ahead of the new one

## `!` first in the box (24 Dec)

Claude Code 2.1.358 in tmux with a fake model: `!` first, also at the head of a paste of several
lines, makes the box a command line. The box stays free while it runs, esc ends it, during a turn
it waits for the end of that. What it wrote goes in as `<bash-input>`, `<bash-stdout>` and
`<bash-stderr>`, no exit code, and past 30,000 characters as the first 2 KB and a file. **The
model answers it at once** (its `respondToBashCommands`).

Ours is the same, but for:

- It costs no turn: the output waits for the next message. Not before a `/command`, which has to
  come first
- During a turn it runs at once. Esc is then for the command, the next one, not within .8s, for
  the turn. Ctrl-c in an empty box ends it too
- The exit code goes along, and the first 8 and last 22 KB: errors come last
- `!` stays in the text, so ctrl-s, undo, vim and up know of no mode. A space before it makes it
  a message, which is also how one that began with `!` comes back into the box
- In a subagent, and as the first message of a new thread, it is refused and the text stays

## Copying (Jacob, 24 Dec)

"the auto copy on highlight is cool" and "copying needs to format properly like it does in
codex and cc". So release copies, and what lands is the text, not the screen:

- Wrapped lines join; real line breaks, blank lines and list indents stay
- Code keeps its exact indentation, tabs and long lines, without our margin or `│`
- Commands and paths come out whole and runnable, never with a wrap or `…` inside
- No bullets of ours, colours, padding or trailing spaces; tables stay readable
- To settle against the real two: whether markdown marks (`**`, backticks, `#`) are copied

## Tables in a message (Jacob, 24 Dec)

Seen in Claude Code 2.1.357 at 150, 90 and 50 wide: columns with lines between all rows,
heads centred, and a line for each cell (`Took: 12.8s`) once a cell would take more than four
rows. Ours are the same but for:

- Columns stay while the tall one is 30 or wider. Claude changes over on a wide screen too
- Short columns keep their width and only the long ones wrap; Claude shrinks all in proportion
- Heads are bold, and code keeps its frame

While a message comes in, a row shows once it is whole, and so does a line that may become a
head. The change from columns to lines can still happen, once, when a long row arrives.

Copied: all of it, or whole rows, is the table as Markdown, in either form. Inside one cell only
that cell's text is marked and copied, wrapped or not, and `\|` is then a plain `|`. A double
click takes a word, a triple click the row.
