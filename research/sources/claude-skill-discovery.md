---
title: Extend Claude with skills
url: https://code.claude.com/docs/en/skills
kind: docs
for: [fleet-instructions]
looked: 2026-12-19
depth: docs
relevance: high
grade: A/fair
origin: anthropic
description: Which skill directories does Claude Code use?
---
# Extend Claude with skills

Why: Which skill directories does Claude Code use?

## Assessment

- Evidence: A. First-party documentation.
- Reasoning: fair. Describes supported behaviour and defaults.
- Interests: The vendor documents its own client.
- Weigh: Installation, version and local settings can change discovery.

## Findings

- [guidance] Personal skills can apply across local projects. ^f1
  > "~/.claude/skills/"
- [guidance] A project skill has a separate path. ^f2
  > ".claude/skills/"

## Read

- Sections on local discovery and scope.

## Not read

- Enterprise administration and hosted environments.
