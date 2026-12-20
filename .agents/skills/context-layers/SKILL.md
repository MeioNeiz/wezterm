---
name: context-layers
description: Organise shared Claude Code and Codex guidance, route path rules and compare instruction layouts.
---

Map what each client actually loads from the working directory. Keep shared
facts in their existing authoritative file. With both guides present, make
AGENTS.md point to CLAUDE.md when it owns the project map. Avoid circular
pointers and preserve another team's guidance.

- Keep constraints needed before any file access and short task pointers in
  the starting guide. Use the project's own rules for file-specific details.
- For Codex, from the project root run this skill's `scripts/rules.py PATH ...`
  with Python 3. Read every listed rule and recheck newly affected paths.
  Inspect nested guides and any unsupported patterns manually.
- Use a skill for a procedure, a linked page for reference material and a
  deterministic check for a mechanical requirement. Keep temporary progress
  in project notes. Check the actual install paths and scope of any hook.
- Check links from a fresh checkout and from a relevant subdirectory.
  Compare the old and new layout with the same fixture and pass criteria.
  Record missed rules, wrong changes, extra prompts and output quality.
  Separate discovery checks from model behaviour. Use real agents only
  when explicitly authorised, respecting project launch and cost constraints.

For a review of existing pages use context-review. Avoid moving shared files,
changing personal settings or installing hooks as a side effect of an audit.
