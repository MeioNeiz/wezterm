# T3 terminal UI: what the T3 server really offers

24 Dec 2026, T3 0.1.18-nightly.20261222.6627. Schemas read from the binary, then called on the
isolated server (`tests/t3_server.py`) with fake agents. No real model, account or T3 was used.
All of it is T3's private RPC: check again after a T3 update.

Commands are sent with `orchestration.dispatchCommand` (`client.command(kind, ...)`) and need
operate. "read" and "operate" are the two scopes we have. Codex ran on a scratch fake
app-server built from codex 0.180.0's own schema, so it shows what T3 sends, not what Codex does.

| feature | RPC or command | scope | tried | effort | catch |
|---|---|---|---|---|---|
| 1 start a thread | `orchestration.launchThread` | operate | works; Codex works | medium | vague errors |
| 1 in a new worktree | same, `workspaceStrategy` | operate | works | small | needs `baseRef` |
| 2 model | `thread.model-selection.set` | operate | works; Codex works | small | names not checked |
| 2 effort | same, `options` | operate | works; Codex works | small | replaces all options |
| 2 permission mode | `thread.runtime-mode.set` | operate | works; Codex works | small | restarts Claude |
| 2 plan mode | `thread.interaction-mode.set` | operate | works; Codex works | small | restarts Claude |
| 2 other provider | `thread.model-selection.set` | operate | works, both ways | small | new session, see below |
| 3 slash and skills | `server.refreshProviders` | read | works; Codex works | medium | ask per folder |
| 4 @file search | `projects.searchEntries` | filesystem:read | refused | small | use `git ls-files` |
| 5 image | `assets.persistChatAttachments` | operate | works; Codex works | medium | 10MB each |
| 6 search all threads | `orchestration.searchThreads` | read | works | small | not titles |
| 6 search one thread | `orchestration.searchThread` | read | works | medium | gives places, no text |
| 7 rename | `thread.metadata.update` | operate | works | small | |
| 7 archive, settle, pin, snooze | `thread.archive` etc. | operate | works | small | settle needs empty queue |
| 7 fork | `thread.fork` | operate | works; Codex works | small | shares the folder |
| 7 roll back, talk only | `checkpoint.rollback` | operate | works; Codex works | medium | fails late |
| 7 roll back files too | same, `restoreFiles` | operate | works in own worktree | medium | often refused |
| 8 context use | in the thread | read | works; Codex works | small | |
| 8 rate limits | `server.getConfig` | read | works; Codex not shown | small | |
| 8 tokens over days | `server.getUsageSummary` | diagnostics:read | refused | | needs Jacob |
| 8 cost of a thread | none | | absent | | |
| 9 subagents | in the thread, own thread each | read | works; Codex schema only | medium | |
| 9 stop a subagent | `subagent.stop` | operate | works for Claude's own, refused for Codex's | small | OK proves nothing |
| 9 background tasks | `orchestration.getThreadFamily` | read | works; Codex schema only | small | |
| 10 suggestions | `orchestration.subscribePromptSuggestion` | read | works; Codex works | small | built |
| 11 bounded history | `subscribeThread`, then HTTP | read | works | large | see below |

## Input and output

- **Start**: `{commandId, projectId, title, modelSelection, runtimeMode, interactionMode,
  workspaceStrategy}`, optional `threadId` (ours is accepted), `generateTitle` and
  `initialMessage {text, attachments}`. Gives `{threadId, projection, resumed}`. Strategy:
  `{type: root}`, `{type: existing_worktree, worktreePath}` or `{type: worktree, baseRef,
  branch?}`. T3 adds a suffix to the worktree's folder, not to the branch
- **Model**: `modelSelection {instanceId, model, options: [{id, value}]}`. The effort option is
  `effort` for Claude, `reasoningEffort` for Codex. Choices: `server.getConfig`,
  `providers[].models[].capabilities.optionDescriptors`. T3 accepts a model that does not exist
- **Modes**: `runtimeMode` approval-required, auto-accept-edits, auto, full-access.
  `interactionMode` default, plan. All accepted during a turn on the isolated server, for
  the next one; the real one refused a mode then. Effort goes to the live Claude process;
  model and modes restart it with `--resume`, same session
- **Slash and skills**: `{instanceId, cwd}` gives `providers[].workspaceSnapshots[]` with
  `slashCommands {name, description, input.hint}` and `skills {name, description, path, scope}`.
  Send as plain text. `$name` of a known skill reaches Claude as `/name`, Codex as `$name`
- **Image**: `{threadId, messageId, attachments: [{type: image, name, mimeType, sizeBytes,
  dataUrl}]}` gives attachments to put in `message.dispatch` with the same messageId. Claude gets
  the picture and its path. Large or other files: `attachments.createUploadUrl`, then a POST to
  the URL it gives (PUT is 404)
- **Search**: `{query, limit}`, 2 to 200 characters, gives threadId, snippet, messageId. Titles
  do not match: filter those from the shell. One thread: `{threadId, query, index}` gives
  totalMatches and entryIds, the ids of items
- That search leaves out archived threads. It gives one hit a thread, and needs a word of three
  letters
- **Archived** threads: `orchestration.getArchivedShellSnapshot {}`, rows as in the shell.
  `subscribeThread` reads one like any other. Sending to one is refused until `thread.unarchive`,
  which starts nothing: the next message goes on in the same session. Archiving cancels its queue
- A call T3 does not know is only an error, the connection stays
- **Fork**: `{sourceThreadId, targetThreadId (we make it), sourcePoint, title, sideChat?}`, point
  `{type: latest_stable}` or `{type: run, runId}`. Native fork at both, for Claude and Codex
- **Rollback**: `{scopeId, checkpointId, restoreFiles}` from the thread's `checkpoints`. The
  answer only means accepted: wait for the runs to say `rolled_back`. Files are refused in the
  project's own folder; in a worktree T3 puts back the whole of it, other agents' work too.
  Built, talk only: `t3-ui.md`
- **Context**: `providerTurns[].tokenUsage {usedTokens, maxTokens, cachedInputTokens}`, also
  `providerThreads[].contextUsage`
- **Limits**: `usageLimits.windows [{label, usedPercent, resetsAt}]` per provider; live from
  `subscribeServerConfig`
- **Subagents**: `subagents[] {title, status, progress, result, childThreadId}`. The child is a
  thread: subscribe to it to read its messages. `pendingBackgroundTasks` on the thread's shell
  row holds commands that outlive the turn
- **Suggestions**: `{threadId}`, a stream of null or `{runId, text}`. On by default in T3. The last
  one comes at once to a later subscriber, and stays when its turn is over or gone

## Moving a thread to another provider

Tried Claude, second Claude instance, third with its own home, Codex, back to Claude.

- Same provider and same home: same session id, resumed, no handoff
- Another provider or home: **a new native session**. T3 gives it the thread so far as text,
  "Context handoff (full_thread_summary)": before the message for Claude, injected as history
  for Codex. No tool state or attachments
- On an account the thread was never on the cold check is about the present session, which is the
  one resumed if the home is the same. With another home that is one enter too many
- Back again: **the first session id is resumed**, with only what it missed
  (`delta_since_target_last_seen`). With the real Claude Code 2.1.358 and a fake model (24 Dec): the
  request has all of the old conversation, so a session that is cold there is paid for in full
- Until its first turn there `activeProviderThreadId` is still the session it leaves. Its runs say
  which one is next and when it last ran (`Thread.next_session`, `next` in cc-t3)
- `getThreadProjection` had 26 of 45 runs, and a session none of them was on is not in it either:
  only a subscription has it (`Thread.lacks`)
- Refused during a turn, and for an instance T3 does not have
- For the UI: say before the switch that the session is new. Whatever is keyed by session id
  (mail, holds, the terminal check) has to look it up again

## Big threads

25 turns with 200 line replies:

| read | bytes | turns | items |
|---|---|---|---|
| `subscribeThread`, as now | 589K | 25 | 87 |
| same, `acceptBoundedSnapshot: true` | 246K | newest 12 | 34 |
| `orchestration.getThreadProjection` | 307K | 22 | 35 |

- **getThreadProjection leaves old items out and does not say so.** `client.projection()` says "a
  thread as it is now": right for its state, wrong for its history. Only `agent_mail.py` uses it
- 400 turns, 24 Dec: `subscribeThread` still sends all of them; the projection has the newest 26
  that count (not those gone back over) and every queued one, so state and cold are right by it
- Older items: GET `/api/orchestration/threads/<id>/history?cursor=<historyCursor>` with the bearer
  token and header `x-t3-orchestration-protocol: 2` (400 without). Gives items, nextCursor,
  hasMoreHistory. Pages plus snapshot held every item

## Build order

1. **Model, effort, permission and plan mode** (small). Used all day in both native tools.
   Validate against `getConfig` and resend every option
2. **Slash commands and skills** (medium), with @files from `git ls-files` (small)
3. **Status line: context and limits** (small). Already in what we receive or one call away
4. **New thread** (medium), then fork (small): `/clear` and `/branch`
5. **Subagents and background tasks** (medium): a row each, open the child to read it
6. **Rollback** (medium), talk only at first: native Esc Esc
7. **Search across threads, rename, archive** (small each)
8. **Images** (medium): the work is the terminal's clipboard, not T3
9. **Suggestions** (small)
10. **Bounded history** (large): scrolling, search and diffs all have to load on demand. Not
    before a real thread is slow: 6,000 items draw in 1.4ms

## Not to be had from T3

- Cost in money, for a turn or a thread. Claude's own figure was sent and T3 does not pass it on
- With our scopes: token totals over days (diagnostics:read), file search (filesystem:read),
  changing T3's settings (settings:write)
- Files rolled back in a folder that other threads share
- Known from before: tool output in events, streaming by word, `createdBy: agent`

## Not checked

- Anything with a real Claude or Codex. For the one real trial thread: does Claude expand
  `@README.md`? T3 passes it on unchanged
- Codex: subagents, background tasks, limits (the fake showed "unsupported")
- Claude hooks, MCP and `/compact` beyond the text reaching the agent

Fakes: `tests/fixtures/fake_claude.py` writes no transcript, so after a permission mode change or
a fork T3 gives a new session with a text handoff. That is the fixture, not T3: a test of 2 or 7
needs a fake that writes `~/.claude/projects/<folder>/<sid>.jsonl`.

Probes, gone after a reboot: `/tmp/claude-1000/s/132689311175/scratchpad`, `python3 -B pN.py --alt`.
p2 modes, p3 start, slash, images, p4 search, p5 and p9 usage and subagents, p6 worktree, fork,
rollback, p8 providers, p10 Codex, p12 big threads.
