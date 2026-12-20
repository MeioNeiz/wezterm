---
title: Claude Code session scheduling
url: https://code.claude.com/docs/en/scheduled-tasks
kind: docs
for: [fleet-continuation]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: anthropic
description: Session scheduling tools and firing conditions
---
# Claude Code session scheduling

Why: Session scheduling tools and firing conditions.

## Assessment

- Evidence: A. First-party documentation for the named product surface.
- Reasoning: fair. Describes the mechanism and its constraints.
- Interests: The vendor documents its own product.
- Weigh: Confirm availability on the installed client separately.

## Findings

- [continuation] Claude can schedule a repeated or one-time prompt in a session. ^f1
  > "Schedule a new task."
- [continuation] The session must be running and idle to service its timers. ^f2
  > "Tasks only fire while Claude Code is running and idle."

## Read

- Session scheduling tools and firing conditions.

## Not read

- Provider internals and cross-account behaviour.
