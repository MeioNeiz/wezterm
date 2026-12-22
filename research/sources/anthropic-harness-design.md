---
title: Harness design for long-running apps
url: https://www.anthropic.com/engineering/harness-design-long-running-apps
kind: article
for: [handover-or-compact]
looked: 2026-12-22
depth: docs
relevance: high
grade: B/strong
description: Anthropic drops context resets once Opus 4.5 no longer needed them
---
# Harness design for long-running apps

Anthropic drops context resets once Opus 4.5 no longer needed them

## Assessment

- Evidence: B. First-hand harness work, few runs.
- Reasoning: strong. Explains what each part was for and removes it when unneeded.
- Interests: Vendor of the model.
- Weigh: Resets were a Sonnet 4.5 workaround.

## Findings

- [context] Resets fixed early wrap-up on Sonnet 4.5. ^f1
  > "we found Claude Sonnet 4.5 exhibited context anxiety strongly enough that compaction alone"
- [context] Opus 4.5 let them drop resets for one compacted session. ^f2
  > "Opus 4.5 largely removed that behavior on its own, so I was able to drop context resets from this harness entirely."
- [context] Resets cost overhead. ^f3
  > "adds orchestration complexity, token overhead, and latency to each harness run"
