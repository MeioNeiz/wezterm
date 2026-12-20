---
title: Using Goals in Codex
url: https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex
kind: docs
for: [fleet-continuation]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: openai
description: Goal lifecycle and evidence for completion
---
# Using Goals in Codex

Why: Goal lifecycle and evidence for completion.

## Assessment

- Evidence: A. First-party documentation for the named product surface.
- Reasoning: fair. Describes the mechanism and its constraints.
- Interests: The vendor documents its own product.
- Weigh: Confirm availability on the installed client separately.

## Findings

- [continuation] A native Goal keeps an objective active across turns. ^f1
  > "Goals are persistent objectives in Codex"
- [continuation] Completion and budgets bound the work. ^f2
  > "paused, resumed, cleared, completed, or stopped by budget"

## Read

- Goal lifecycle and evidence for completion.

## Not read

- Provider internals and cross-account behaviour.
