---
title: WSL fleet thresholds
url: file:///home/jmu/personal/wezterm/fleet/context_budget.py
kind: project
commit: working-tree-bd83941fc563736c1ed4deb3e95813f70e5be24e
for: [astra-workflow]
looked: 2026-12-19
depth: code
relevance: high
grade: B/fair
origin: wsl-tooling
description: How policy converts percentages into tokens.
---
# WSL fleet thresholds

Why: How policy converts percentages into tokens.

## Assessment

- Evidence: B. Four local threads, one CLI build and one checkout.
- Reasoning: fair. Thresholds, levels and freshness in context_budget.py.
- Interests: This team develops the policies it measures.
- Weigh: Evidence of local state only. No blind comparison of task quality.

## Findings

- [context] Astra leads have earlier thresholds. ^f1
  > "default = (45, 60, 80) if lead else (55, 70, 85)"
- [context] A token cap can lower a threshold. ^f2
  > "min(cap, (window*p + 99)//100)"
- [context] These are policy choices. ^f3
  > "These are provisional, never model limits."

## Read

- Thresholds, levels and freshness in context_budget.py.

## Not read

- Live transfer delivery.
