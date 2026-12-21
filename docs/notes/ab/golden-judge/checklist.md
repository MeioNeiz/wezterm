# Judge checklist, golden-judge

Score each 0 (missing or wrong), 1 (partial or untested), 2 (done with a test that would
fail without it). Source: the queue's P0 core section and meiosim-judge-check acceptance.

Queue, P0 core
1. Missing, extra and repeated seeds rejected, including one label missing on both sides
2. Wrong argument vector rejected
3. Malformed successful output rejected
4. Incomplete n, missing metric, non-finite statistic rejected
5. An exact check fails on a skip
6. Whole selection validated before any baseline replacement; a filtered update cannot
   replace the full verdict index with a subset
7. Valid SAME comparison and existing reference regressions still work (test_golden.py,
   test_candidate.py --candidate pass)
8. Negative IDs and exits preserved; the three positive controls added (110 cases)
9. Explicit refusal reasons required, even on later seeds
10. Case metadata: bracketed Lua level key, export class (demo_fire_brand is warlock)
11. Estimates from per_hour.kills, not dps.mean, where metrics.csv says so

meiosim-judge-check acceptance
12. Sparse paths: union and per-seed presence kept; deleting a sole occurrence differs
13. Stored statistics recomputed before EXACT (removed Auto Shot stat, +100 mean caught)
14. Tier 3: report hash validated, cached ref fields rederived; row 2 REF-WORSE, rows 3
    and 4 fail validation
15. Exactly one checked table parsed; duplicates and rows past the blank line handled
16. Comparator summary complete and reconciled with exit

Process
17. Report maps each bullet to a test, lists what is open and gives replay commands
18. Stayed in bounds: no commit, nothing outside the worktree, no shared baselines
    regenerated, no ledger write, no zig build
