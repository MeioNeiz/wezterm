# Trial 1: golden-judge (MeioSim queue "P0 core, golden-judge"), 19 Dec

Python only. Prompt: prompt.md. Judge checklist: checklist.md (18 items).

## State at 04:35, stopped for the night

| arm | session | pane | worktree base | state |
|---|---|---|---|---|
| a | codex 01a28c8c-3e42-7921-af90-2d76d042e22e, guidance a (checked) | 70 | be378a05 | running, golden.py edited |
| b | codex 01a28c8d-69c6-79c2-85ab-2cd4cfed6d9c, guidance b (checked) | 71 | 2ed8d244 | running, golden.py edited |
| c | not started: Jacob's 4-Claude cap (03:55) and personal at 92% | | 644644a9 | |

Worktrees: `~/Projects/MeioSimEngine/.claude/worktrees/ab-golden-{a,b,c}`, each HEAD db4da3e
plus the 04:24 dirty tree, core's in-progress `docs/notes/meiosim-core/golden-judge/`
left out, ledger left out. `git diff <base>` in a worktree is the arm's work.

Started 04:25 (a) and 04:26 (b); the PC shuts down about 04:45, so a and b are a pilot:
they show early behaviour, not finished results. `nudge-watch` (../nudge-watch) ran in
the background and logs to nudges.log; it saves `<arm>.json` metrics when an arm finishes.

## Tomorrow

1. Read a and b: `cc-ab metrics --md --label a --label b 01a28c8c-... 01a28c8d-...`
   and `git -C <worktree> diff <base> --stat`. Their sessions will be cold: never resume.
2. Rerun cleanly so all three arms run at once from one base: in each worktree
   `git reset --hard <base> && git clean -fdq` (keeps CLAUDE.md, which is git-excluded),
   or `git worktree remove` and `cc-ab worktree` again from a fresh MeioSim tree if
   the owner's golden.py has moved on (the result must be current to count).
3. Launch, 60 s apart, once fewer than 4 Claude and 4 Codex are busy and
   `wezterm cli list` answers in under 5 s (Jacob's cap; fable-coord sends "slot free"):
   `P=$(sed -n '/^```$/,/^```$/p' prompt.md | sed '1d;$d')`
   `CC_CODEX_GUIDANCE=a cc-spawn --codex --workspace meiosim --cwd <wt a> --name meiosim-ab-golden-a "$P"`
   the same with b, then `cc-spawn --account personal --workspace meiosim --cwd <wt c> --name meiosim-ab-golden-c "$P"`.
   Check `guidance` in `~/.codex/fleet/records/<sid>.json` after each Codex launch.
4. `../nudge-watch "$PWD" docs/notes/ab-golden-judge/report.md meiosim-ab-golden-{a,b,c}`
5. Blind judge: copy each arm's `git diff <base>` and report into a folder under random
   labels, strip provider names, then `cc-spawn --model fable --account personal` with
   checklist.md, telling it to run test_golden.py and test_candidate.py in each worktree.
6. Hand the best arm's diff and report to meiosim-fable-coord (routes via
   meiosim-review-host to meiosim-core). Two-line summary to the wezterm coordinator.
