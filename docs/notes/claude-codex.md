# Working with Claude Code and Codex in WezTerm

19 December 2026. Claude Code 2.1.353 and Codex CLI 0.179.0 in WSL.

## What each agent gets

| Layer | Claude Code | Codex CLI here |
|---|---|---|
| Personal | `~/.claude/CLAUDE.md` covers style, comments, context and tools. | `~/.codex/AGENTS.md` covers fleet operations, leadership and [working preferences](../../fleet/working-style.md). |
| Project | [CLAUDE.md](../../CLAUDE.md) maps the repo and records constraints. | [AGENTS.md](../../AGENTS.md) points to the same map and now adds working preferences and checks. |
| File rules | Claude selects matching `.claude/rules/` files on access. | Codex must consult the path patterns as work expands. A board fix needs both shell and screen rules. |
| Skills | `~/.claude/skills/fleet` points to [the Claude skill](../../skills/fleet/SKILL.md). | [`$wezterm-fleet`](../../.agents/skills/wezterm-fleet/SKILL.md) covers status, evidence and handovers across WSL projects. |
| Continuity | Claude has its own history and optional project memory. | The [WSL hooks](../codex.md#context-and-notes) maintain a thread checkpoint. Both can read project notes and the worktree. |

When both guides exist, [Claude's default](https://code.claude.com/docs/en/memory#agentsmd)
favours CLAUDE.md. [Codex](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
selects one file per directory down to the launch directory. Even configuring
CLAUDE.md as a fallback leaves it out when AGENTS.md is present. Keep the map
in one place. The Codex pointer requires an actual file read.

The [Claude skill](https://code.claude.com/docs/en/skills) includes Claude-only
messaging and source closure. The Codex version links to the mixed-provider
runbook instead of inheriting those actions. [Codex CLI](https://learn.chatgpt.com/docs/build-skills)
can list just skill names and paths at startup. The explicit name in AGENTS.md
helps with questions such as “Which of my agents actually needs me?”

## Working together

Give a task one owner. When a second agent is explicitly requested, a useful
split is one writer and one reviewer. Either provider can do either job.
For example, the writer fixes a board width bug. The reviewer independently
tries a 50-column board with a wide title in a disposable fixture and reports
the measured width. The owner checks the diff and resolves any failure.

For a change of owner use the [handover procedure](../codex.md#transfer-and-recovery).
Record the outcome, changed paths, checks and remaining uncertainty in project
notes. A new provider gets a brief and verifies the checkout. Keep the source
inactive and confirm acceptance before treating the work as transferred.

## Personal workflows in WSL

The installation uses seven links in `~/.agents/skills/` and one marked
`wezterm-workflows` section in `~/.codex/AGENTS.md`. Start a new Codex session
for the full guidance. The following examples work from any WSL checkout
with this installation. Use `/skills` to see the complete list.

| Skill | Selection | Example |
|---|---|---|
| [diagnose](../../.agents/skills/diagnose/SKILL.md) | Manual | `$diagnose Why does the board overflow at 50 columns?` |
| [grill](../../.agents/skills/grill/SKILL.md) | Manual | `$grill Help me settle the design before we implement it.` |
| [retro](../../.agents/skills/retro/SKILL.md) | Manual | `$retro Where did I have to nudge you in this session?` |
| [context-layers](../../.agents/skills/context-layers/SKILL.md) | Automatic or named | `$context-layers Split these instructions by task.` |
| [context-review](../../.agents/skills/context-review/SKILL.md) | Automatic or named | `$context-review Find broken guidance links and duplicated rules.` |
| [josearch](../../.agents/skills/josearch/SKILL.md) | Automatic or named | `$josearch What do our notes already establish about handovers?` |
| [wezterm-fleet](../../.agents/skills/wezterm-fleet/SKILL.md) | Automatic or named | `$wezterm-fleet Which agents need my attention?` |

The three manual skills preserve Claude's explicit invocation setting. The
design interview leaves decisions with the user and investigates facts locally.
The retrospective distinguishes an avoidable stop from a genuine permission
or handover boundary. Research uses the existing josearch CLI. The two LSP
plugins and provider-synced tools were outside the seven personal workflows.

The [rule selector](../../.agents/skills/context-layers/scripts/rules.py) takes
project-relative paths and lists matching rules, including nested ones.
Run it from the project root. Without PyYAML it lists all candidates.
Check linked rule directories and unusual glob syntax manually. It relies on
the agent running it as paths change. The [Codex checker](../../.agents/skills/context-review/scripts/check.py)
checks local Markdown links and required skill fields in Git-visible guides.
The existing Claude checker covers additional documentation and history.

### Installation and removal

From this checkout, `wsl/codex-workflows` previews or checks the installation.
`wsl/codex-workflows --install` applies it. The script checks all seven link
targets and refuses conflicting files or a changed managed section.
`wsl/codex-workflows --remove` removes the personal links and that section
while retaining unrelated guidance. The project skills remain available here.
The links point at this working tree. Remove them before relocating the checkout
or changing the managed text in fleet/working-style.md. There is no hook,
permission, model or Claude configuration change.

### Verification

- `python3 -B tests/workflows.py` and `python3 -B tests/instructions.py`
  cover discovery, manual selection policy, rule matching, a broken guide,
  repeat installation, collisions, preservation of unrelated edits and
  rollback after a failed write. All seven skills passed the skill validator.
- `python3 -B tests/continuity.py` exercises progress questions, open work,
  compaction, interruptions, holds, permission waits and pending transfers.
- In two disposable copies of the board padding function, a deliberately
  introduced clipping error produced 51 characters for a 50-character field.
  Restoring the implementation returned 50 for both ASCII and accented text.
  This checks the reproduction method. No production board code changed.
- The installation survived the 03:18 WezTerm closure. The restored thread
  kept its original UUID and work record. The personal guidance and four
  automatically discoverable workflows were present after restoration.
- 23 isolated tests passed in total. The six rerun after restoration covered
  the mixed roster, board sizes, mixed-worker succession, both replay guards
  and a cold Claude lead handing work to Codex. No live pane received input.
- [Research and sources](../../research/questions/fleet-instructions.md) are
  in josearch. No new agent or paid comparison run was launched.

For a future authorised comparison, give each client the same failing fixture
in its own checkout. Measure whether it finds both rules, reproduces the
symptom, checks the fix and finishes without nudges. The CLI tests establish
discovery and workflow mechanics. They cannot establish equal model behaviour.
