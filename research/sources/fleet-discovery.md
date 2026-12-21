---
title: Codex instruction discovery in WSL
url: file:tests/instructions.py
kind: dataset
for: [fleet-instructions]
looked: 2026-12-19
depth: ran
relevance: high
grade: B/fair
origin: wsl-tooling
description: What did Codex CLI 0.179.0 load in a clean home?
---
# Codex instruction discovery in WSL

Why: Check whether the settings work with the installed client.

## Assessment

- Evidence: B. Disposable repository, synthetic markers, local CLI 0.179.0.
- Reasoning: fair. Examines what is available at launch.
- Interests: We maintain the instructions and the fixture.
- Weigh: A prompt listing cannot demonstrate compliance by the model.

## Findings

- [guidance] A sibling CLAUDE.md was selected as a fallback only after removing AGENTS.md. ^f1
  > "test_start_directory_and_fallback (__main__.Instructions.test_start_directory_and_fallback) ... ok"
- [guidance] A personal skill link made the workflow visible from another repository. ^f2
  > "test_personal_skill_link (__main__.Instructions.test_personal_skill_link) ... ok"

## Read

- Results of python3 -B tests/instructions.py.

## Not read

- No user prompts, credentials, model responses or other projects involved.
