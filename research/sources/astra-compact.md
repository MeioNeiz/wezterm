---
title: Responses API compaction
url: https://developers.openai.com/api/docs/guides/compaction.md
kind: docs
commit: 
for: [astra-workflow]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: openai
description: What compaction is meant to retain.
---
# Responses API compaction

Why: What compaction is meant to retain.

## Assessment

- Evidence: A. Canonical reference for this surface.
- Reasoning: fair. Overview and server-side mechanism.
- Interests: OpenAI publishes guidance for its own product.
- Weigh: Use for documented behaviour. Local results require tests.

## Findings

- [context] Compaction aims to preserve useful working state. ^f1
  > "reduce context size while preserving state needed for subsequent turns."

## Read

- Overview and server-side mechanism.

## Not read

- Tool-specific API examples.
