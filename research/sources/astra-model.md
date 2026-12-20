---
title: Astra model card
url: https://developers.openai.com/api/docs/models/gpt-6.3-astra.md
kind: docs
commit: 
for: [astra-workflow]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: openai
description: Which limits belong to the API?
---
# Astra model card

Why: Which limits belong to the API?

## Assessment

- Evidence: A. Canonical reference for this surface.
- Reasoning: fair. Effort and context limits.
- Interests: OpenAI publishes guidance for its own product.
- Weigh: Use for documented behaviour. Local results require tests.

## Findings

- [context] The API lists a window of 1.05 million tokens. ^f1
  > "1,050,000 context window"
- [effort] Five fixed API effort levels are documented. ^f2
  > "choose `low`, `medium`, `high`, `xhigh`, or `max`"

## Read

- Effort and context limits.

## Not read

- Rates are separate from plan usage.
