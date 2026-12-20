---
status: answered
priority: soon
area: fleet
tags: [guidance]
description: How can Codex follow the same project conventions as Claude Code?
---
# How can Codex follow the same project conventions as Claude Code?

Feeds: AGENTS.md and docs/notes/claude-codex.md.

## Answer

Keep this checkout's project map in CLAUDE.md. Point to it from AGENTS.md and
tell Codex when to select matching rules again. Use a small Codex skill for
mixed sessions. Keep provider-specific launch, acceptance and recovery details
in the existing runbooks (C1 to C5). The new project entry point applies here.
See the notes for the separate personal scope.

## Claims

- C1: Codex selects one guide per directory on its startup path. for: [[codex-guidance#^f1]], [[codex-guidance#^f2]], [[fleet-discovery#^f1]]
- C2: With both files here Claude defaults to CLAUDE.md and can load path-specific rules as it works. for: [[claude-guidance#^f1]], [[claude-guidance#^f2]]
- C3: Claude has separate personal and project skill locations. for: [[claude-skill-discovery#^f1]], [[claude-skill-discovery#^f2]]
- C4: Codex supports linked skill folders and recent CLIs emphasise names in initial context. for: [[codex-skill-discovery#^f1]], [[codex-skill-discovery#^f2]], [[fleet-discovery#^f2]]
- C5 (inferred): Keep one project map with distinct entry points and name the fleet workflow explicitly. from: C1, C2, C3, C4

## Disagreements

Claude can be configured to load both guides. That setting only affects Claude.
Codex fallback filenames still select a single file at each level. A shared
skill directory also does not make Claude-only operations portable.

## Open

- Test instruction adherence on matched disposable tasks before claiming a
  quality improvement. See docs/notes/claude-codex.md for the comparison.
