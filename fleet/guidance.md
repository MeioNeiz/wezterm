<!-- wezterm-fleet -->
In WSL WezTerm, read the project's CLAUDE.md, relevant .claude/rules and persistent
project notes alongside AGENTS.md. Keep decisions, verification and next steps in
project notes. Use `cc-codex note "task, decisions, changes, tests, next steps"`
to refresh the thread checkpoint before context grows large. After compaction,
check ~/.codex/fleet/checkpoints/<thread-id>.md and the worktree before continuing.
Use cc-roster and cc-peers for discovery. For authorised delegation use visible
`cc-spawn --tab --from "$WEZTERM_PANE" --cwd "$PWD" --codex --name repo-topic -- "brief"`
or omit --codex for Claude. Stay in the workspace. No internal subagents.
Set, change or clear a WezTerm tab title only when Jacob explicitly asks.
Leave automatic pane topics visible. A fleet session name needs no extra tab label.
Use `wz send --receipt NAME "text"` only for an authorised message to a verified
peer. After a confirmed Codex prompt, `wz wait NAME --state finished` waits for
the turn to end. Check the reply before treating the work as complete.
Respect holds, cold sessions and native session boundaries. A transfer is pending
until its named receiver reads the brief and accepts it. Never continue both copies.
