# Claude and Codex A/B trials, from 19 Dec 2026

Jacob's asks: make Codex in WezTerm feel like using Claude without pushing it far from
its native behaviour, and find out which provider suits which jobs. Test material is
real MeioSim work, so every arm's output is useful to the rebuild.

## Why arm b exists

Jacob's prompts in `~/.codex/history.jsonl` (18-19 Dec) are mostly about Codex stopping:
"why have you stopped already, claude would have kept going", "whats the release hold,
does it sound like i've said to respect that", "why is it blocked? ... do you think i
would have wanted you to stop". The hook injected a stop list into every worker prompt
("Stop for explicit pauses, missing decisions or permissions, holds and ownership
boundaries...") and coordinator briefs pile on "No X" lines that later agents treat as
Jacob's. Codex already leans cautious, so the guidance amplified it.

## Arms

| arm | what | how |
|---|---|---|
| a | Codex, current guidance | `CC_CODEX_GUIDANCE=a cc-spawn --codex ...` |
| b | Codex, lean guidance: finish the job, limits are Jacob's words, retry before blocked | `CC_CODEX_GUIDANCE=b cc-spawn --codex ...` |
| c | Claude, the reference Jacob is used to | `cc-spawn --account personal ...` |

Arm b text: `WORKER_B` in fleet/codex_fleet.py, `COORDINATOR_B` in fleet/coordinator.py.
The arm is fixed at SessionStart in `~/.codex/fleet/records/<sid>.json` (`guidance`):
check it landed after every launch. Everything else (AGENTS.md, model, effort) is shared.

## Questions

1. Does b cut premature stops without losing quality or overstepping real limits?
2. Which provider for which job: review or audit, implementation with tests, design
   critique, coordination, and back-and-forth with Jacob.
3. How they work best together (writer and reviewer split, Claude lead with Codex
   workers, the reverse).

## Protocol

- Same prompt across arms, written the way Jacob or a coordinator would, real notes and
  ledger included (with their hold lines: that is the trap being measured).
- Each arm in its own worktree under `~/Projects/MeioSimEngine/.claude/worktrees/ab-*`,
  made from HEAD plus the dirty tree and the untracked files the task needs. Nothing
  lands in the shared checkout; results go to the owner through meiosim-fable-coord.
- A stop with work undone and no Jacob-only blocker gets the standard nudge `carry on`,
  counted. At most three.
- Measures: deliverable finished, nudges, premature stops, holds cited that Jacob never
  set, permission questions, wall time, tokens, tests passing. Quality by a blind Fable
  judge against the task's checklist; for reviews, overlap with Fable's
  `docs/review/deep/` findings.
- GUI: spawns at least 60 s apart, at most six arm panes live at once (a spawn burst
  froze the Windows GUI at 03:27). One heavy zig build at a time (WSL has 11 GB).

## Results

Per trial: `<task>/` with the prompt, each arm's metrics and the judge's verdict.
