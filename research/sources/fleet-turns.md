---
title: MeioSim coordinator turn counts
url: file:research/raw/fleet-turns.txt
kind: dataset
for: [fleet-coordinator-choice]
looked: 2026-12-19
depth: ran
relevance: high
grade: B/fair
origin: wsl-tooling
description: How often did peers and timers start coordinator turns?
---
# MeioSim coordinator turn counts

How often did peers and timers start coordinator turns?

## Assessment

- Evidence: B. Five local Claude Code transcripts across two windows, 129 completed turns.
- Reasoning: fair. Counts reconcile with turn records. Timing measures the lead alone.
- Interests: Observations of one project and team, with no paired Codex run.
- Weigh: Local scheduling evidence only.

## Findings

- [continuation] Peer reports started most turns in the evening sample. ^f1
  > "09 Dec 19:33-23:30 GMT | 88 turns | 63 peer | 14 scheduled | 7 user | 4 handover | 2336552 ms"
- [continuation] No user prompt was needed during the overnight sample. ^f2
  > "12 Dec 01:00-05:00 GMT | 41 turns | 23 peer | 18 scheduled | 0 user | 0 handover | 388106 ms"
- [continuation] Scheduled starts included recurring and one-off checks. ^f3
  > "Recurring fires 14 and 16 respectively. One-off fires 0 and 2."
- [ownership] Both samples used Opus 5.5. ^f4
  > "Assistant model claude-opus-5-5 in both windows."

## Read

- Coordinator event types, opening input categories, duration and model metadata.

## Not read

- Worker transcripts and the quality of each outcome were outside this count.
