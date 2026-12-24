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
| `!` first | shell mode | same | types ! | later: T3 has no call for it found |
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

## Copying (Jacob, 24 Dec)

"the auto copy on highlight is cool" and "copying needs to format properly like it does in
codex and cc". So release copies, and what lands is the text, not the screen:

- Wrapped lines join; real line breaks, blank lines and list indents stay
- Code keeps its exact indentation, tabs and long lines, without our margin or `│`
- Commands and paths come out whole and runnable, never with a wrap or `…` inside
- No bullets of ours, colours, padding or trailing spaces; tables stay readable
- To settle against the real two: whether markdown marks (`**`, backticks, `#`) are copied
