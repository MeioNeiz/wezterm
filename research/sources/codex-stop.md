---
title: Codex hook outputs
url: https://learn.chatgpt.com/docs/hooks
kind: docs
for: [fleet-continuation]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: openai
description: Stop continuation and recursion guard
---
# Codex hook outputs

Why: Stop continuation and recursion guard.

## Assessment

- Evidence: A. First-party documentation for the named product surface.
- Reasoning: fair. Describes the mechanism and its constraints.
- Interests: The vendor documents its own product.
- Weigh: Confirm availability on the installed client separately.

## Findings

- [continuation] A Stop decision can request another turn with a reason. ^f1
  > "automatically creates a new continuation prompt"
- [continuation] The active flag identifies a previously continued turn. ^f2
  > "Whether this turn was already continued by `Stop`"

## Read

- Stop continuation and recursion guard.

## Not read

- Provider internals and cross-account behaviour.
