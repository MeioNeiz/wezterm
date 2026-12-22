---
title: Context Rot Quantified
url: https://www.boolean.ai/blog/context-rot-quantified
kind: article
for: [handover-or-compact]
looked: 2026-12-22
depth: docs
relevance: high
grade: B/fair
description: Agentic coding with 0k, 250k and 500k of prefilled context
---
# Context Rot Quantified

Agentic coding with 0k, 250k and 500k of prefilled context

## Assessment

- Evidence: B. Controlled, but 20 tasks and Opus 5, not 5.6.
- Reasoning: fair. Related and unrelated context separated.
- Interests: Company blog.
- Weigh: Shows full against empty, not 250k against 400k.

## Findings

- [context] Related context cut Opus 5 pass rate. ^f1
  > "now drops from 50% pass rate to 40% pass rate, when the context is related to task"
- [context] Unrelated context did not. ^f2
  > "the performance decline for Claude Opus 5 is very limited and within evaluation noise"
