---
title: Claude Code model configuration
url: https://code.claude.com/docs/en/model-config
kind: docs
for: [handover-or-compact]
looked: 2026-12-22
depth: docs (auto-compaction)
relevance: high
grade: A/fair
description: Auto-compact window defaults and overrides
---
# Claude Code model configuration

Auto-compact window defaults and overrides

## Assessment

- Evidence: A. Canonical product docs.
- Reasoning: fair.
- Interests: Vendor.
- Weigh: Defaults change by version, recheck.

## Findings

- [context] Default window on 1M models is 400K. ^f1
  > "is 400K, so your session compacts near 400K tokens"
- [context] Vendor tunes auto for cost and performance. ^f2
  > "an auto-compact window that Anthropic tunes per model for the best cost and performance"
