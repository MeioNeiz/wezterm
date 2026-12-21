---
title: Codex subagents
url: https://learn.chatgpt.com/docs/agent-configuration/subagents.md
kind: docs
commit: 
for: [astra-workflow]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: openai
description: Which work can proceed independently?
---
# Codex subagents

Why: Which work can proceed independently?

## Assessment

- Evidence: A. Canonical reference for this surface.
- Reasoning: fair. Delegation guidance.
- Interests: OpenAI publishes guidance for its own product.
- Weigh: Use for documented behaviour. Local results require tests.

## Findings

- [prompts] Parallelise discovery and independent checks first. ^f1
  > "use parallel agents for read-heavy tasks"
- [evaluation] Concurrent writers may conflict. ^f2
  > "conflicts and increase coordination overhead."

## Read

- Delegation guidance.

## Not read

- Native agent setup differs from WezTerm.
