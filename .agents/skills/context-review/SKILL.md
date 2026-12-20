---
name: context-review
description: Audit existing agent instructions, skills and linked documentation for missing guidance, duplication and stale references.
---

From the project root, run this skill's `scripts/check.py` with Python 3 for
Codex guidance and skill links. For the wider Claude and docs sweep, if present
run `node ~/.claude/skills/context-review/check.mjs`. Check the configured
classes before interpreting counts. A missing Claude hook says nothing about
whether Codex has an equivalent check.

Inspect the lines behind the highest-impact findings first. Follow the route
from a real task to its instructions. Check stale dates, duplicate rules,
broken pointers, old decisions presented as current and pages with no route.
A ledger may legitimately contain history. Compare the findings with actual
files, settings and recent changes before treating them as defects.

Group repeated instances by what an agent would get wrong. Give the file,
line, impact and smallest fix. Distinguish absent guidance from a missed
pointer or a mechanical check that never runs. Preserve unique facts and other
owners' edits. When asked to fix, change the authoritative source, update
pointers and rerun the checks. For review only, report the proposed changes.
