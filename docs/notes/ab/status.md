# A/B programme state, 19 Dec 04:35 (stopped for the night)

- Harness: `bin/cc-ab` (worktree, metrics) and `tests/ab.py`, committed 53524aa (4 tests
  pass). `nudge-watch` here: the standard nudge applied the same way to every arm
  (idle 60 s, deliverable missing: "carry on", at most 3), so a capped lead loses no
  wall time. Untested end to end yet; not committed (commit hold from pane 48 until
  Jacob decides on the Codex integration unit)
- Trial 1, golden-judge: pilot only (a and b started, c held). See golden-judge/README.md
- Limits learnt tonight: Jacob's cap is at most 4 Claude and 4 Codex busy (03:55, "be a
  bit careful of using all usage"); it replaced "spend all before 08:20". Claude slots
  come from meiosim-fable-coord as it tapers. MeioSim direct work is winding down; the
  A/B arms count as Claude/Codex work
- Next trials, in order: golden-judge rerun (all three arms), design critique scored
  against committed findings in MeioSim docs/review/deep/ only, then hunter-reach in zig
  (one build at a time)
- No findings yet: nothing finished. First observation, both Codex arms went straight to
  editing golden.py within 3 minutes with no question asked and no hold cited
