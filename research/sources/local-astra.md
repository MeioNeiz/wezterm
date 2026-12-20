---
title: WSL session observations
url: file:///home/jmu/.codex/models_cache.json
kind: dataset
commit: 
for: [astra-workflow]
looked: 2026-12-19
depth: ran
relevance: high
grade: B/fair
origin: wsl-tooling
description: Which window do local threads report?
---
# WSL session observations

Why: Which window do local threads report?

## Assessment

- Evidence: B. Four local threads, one CLI build and one checkout.
- Reasoning: fair. Numeric metadata for four tooling threads.
- Interests: This team develops the policies it measures.
- Weigh: Evidence of local state only. No blind comparison of task quality.

## Findings

- [context] The catalogue specifies a 95% effective fraction. ^f1
  > "context_window=272000 effective_context_window_percent=95"
- [context] The coordinator reached 156,520 tokens. ^f2
  > "samples 66 windows [258400] peak 156520 compacted records 0"
- [context] The status worker reported the same window. ^f3
  > "samples 32 windows [258400] peak 54337 compacted records 0"
- [context] The bridge worker reported the same window. ^f4
  > "samples 24 windows [258400] peak 61445 compacted records 0"
- [context] The handover worker reported the same window. ^f5
  > "samples 45 windows [258400] peak 147698 compacted records 0"
- [context] Local lead thresholds in tokens. ^f6
  > "coordinator checkpoint, handover, urgent [116280, 155040, 200000]"
- [context] Local worker thresholds in tokens. ^f7
  > "worker checkpoint, handover, urgent [142120, 180880, 219640]"
- [context] Later read-only replay in the same coordinator recorded two native compactions at a constant effective window. ^f8
  > "compact 1 before gpt-6.3-astra 245181 258400 first paired after gpt-6.3-astra 19470 258400"
  > "compact 2 before gpt-6.3-astra 245076 258400 first paired after gpt-6.3-astra 20322 258400"

## Read

- Numeric metadata for four tooling threads.
- Reproduce the later observation in the tooling coordinator with
  `python3 -B tests/context_eval.py "$CODEX_THREAD_ID"`. The history grows.
  These samples describe utilisation and recovery only.

## Not read

- No transcript contents or quality judgements.
