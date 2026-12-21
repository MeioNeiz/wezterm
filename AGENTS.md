Read CLAUDE.md for the shared project rules. Its automatic loading notes describe
Claude Code. Before editing, run `python3 .agents/skills/context-layers/scripts/rules.py`
from the repo root with the affected paths and read every match. For example,
bin/cc-board needs shell-scripts.md AND screen.md. Recheck when paths change.

For WSL integration see docs/codex.md. For work in progress check the relevant
docs/notes/ entry, docs/codex-checkpoint.md and the current diff. Preserve other
agents' edits. For session status or handover use $wezterm-fleet.
Delegate only when requested, in visible WezTerm panes in this workspace.

Use isolated fixtures. Leave live sessions untouched. For a bug, reproduce the
failure in a fixture, check the fix and review the diff. Distinguish what the
fixture proved from what still needs the desktop.

If your personal guidance lacks the wezterm-workflows section, read
[working preferences](fleet/working-style.md). Use the local skill paths above
in a checkout without the personal links.
