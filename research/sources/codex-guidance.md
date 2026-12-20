---
title: Custom instructions with AGENTS.md
url: https://learn.chatgpt.com/docs/agent-configuration/agents-md
kind: docs
for: [fleet-instructions]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: openai
description: Which files reach Codex at launch?
---
# Custom instructions with AGENTS.md

Why: Which files reach Codex at launch?

## Assessment

- Evidence: A. First-party documentation.
- Reasoning: fair. Describes supported behaviour and defaults.
- Interests: The vendor documents its own client.
- Weigh: Installation, version and local settings can change discovery.

## Findings

- [guidance] Discovery follows the path from the root to the starting directory. ^f1
  > "Codex walks down to your current working directory"
- [guidance] A fallback cannot add a second guide beside AGENTS.md. ^f2
  > "Codex includes at most one file per directory."

## Read

- Sections on local discovery and scope.

## Not read

- Enterprise administration and hosted environments.
