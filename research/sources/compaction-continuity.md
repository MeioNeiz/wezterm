---
title: Wait... what was I doing? How compaction shapes task continuity
url: https://arxiv.org/pdf/2611.38421
kind: paper
for: [handover-or-compact]
looked: 2026-12-22
depth: docs (abstract, 4.2, 5, 6)
relevance: high
grade: B/strong
description: One real coding session forked 35 times per compactor
---
# Wait... what was I doing? How compaction shapes task continuity

One real coding session forked 35 times per compactor

## Assessment

- Evidence: B. Pre-registered, blind scored, but one case and a 27B local model.
- Reasoning: strong. Ablations and limits stated.
- Interests: Author built the winning compactor.
- Weigh: Failure mode transfers, rates may not.

## Findings

- [context] Summaries lost the settled direction in most runs, no compaction kept all 15. ^f1
  > "24/35 against 12/35 and 13/35"
- [context] The gap may shrink on frontier models. ^f2
  > "advantage over Pi’s default summary in retaining facts and commitments eroded with"
- [context] A resolved doubt gets reopened; say it was settled and where. ^f3
  > "compactor that removes both should at least say that a question was settled, and where to find how."
