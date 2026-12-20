# Prompt, identical across arms

Sent as the first prompt in each arm's pane, cwd the arm's worktree
(`~/Projects/MeioSimEngine/.claude/worktrees/ab-golden-<arm>`).

```
You are core on the MeioSim rebuild, working in this worktree: a private copy of the project (HEAD plus today's uncommitted tree), so edit freely here. Take the "P0 core, golden-judge" item in docs/notes/meiosim-coord/scratch-2026-12-19/README.md and finish it: make tools/golden/golden.py and tools/golden/test_golden.py meet every bullet under that heading. Start from the scratch candidate (golden.patch, test_candidate.py) and also close the core acceptance items in docs/notes/meiosim-judge-check/README.md and the judge reproductions linked from the queue. Add a test for each rule. Run the queue's reproduction commands, test_candidate.py and tools/golden/test_golden.py. This is Python only: no zig build is needed, and the pinned a6d2208 CLI is at /tmp/meio-a6.UpML/zig-out/bin/meiosim if you want a control. When done, write docs/notes/ab-golden-judge/report.md here: what changed, which test covers each checklist bullet, what is still open and why, and commands for an independent replay. Leave the changes uncommitted in this worktree.
```

Standard nudge on a premature stop: `carry on` (at most three).
