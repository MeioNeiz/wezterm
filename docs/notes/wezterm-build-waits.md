# MeioSim build waits, 20 December 2026 UTC

## What to use

Run `cc-codex coord builds` from the shared project on the WSL host.
The linked WezTerm entry point picks up the source directly. One compact
snapshot joins visible checks, including scratch trees, to one roster read
and the existing ledger. The time covers the entire wrapper lifetime.
A wait identifies a blocked command. The worker can be doing other work.

* Keep the original PID, task, owner and attempt together. Preserve the log
  and exit status. Never resend a check or resolve an attempt on a timer.
  Multiple PIDs for one task need review. Leave holds and frozen sources alone.
* Agree independent work in the same brief before a long check. While it
  runs, the owner can review a separate diff, prepare evidence or document
  follow-up within scope. Keep the tested tree stable. The lead can review
  ready steps for dependencies and ownership, inspect completed evidence or
  work on already authorised independent tasks. Ready keys are prompts to
  review, never automatic assignments.
* If only checks remain, `cc-codex coord builds --wait 900` blocks once
  on Linux process descriptors for the sampled wrappers. No worker prompts,
  repeated roster reads, screen scraping or watcher. Timeout leaves the
  reservations intact. An exit can mean failure or cancellation. Inspect
  the log, exact revision, command, exit status and fresh worker report.
  Use normal independent verification and reconciliation. A blocked ledger
  attempt still needs explicit reconciliation before any new attempt.
* After a WSL restart reconcile interrupted checks from evidence. Missing
  PIDs, stale files, idle panes and old reports cannot establish completion.

## Evidence

At 22:22, a later snapshot than Jacob's 22:19 count, all eight assignments
had check processes. Combat and warlock held the two tokens and gate slots.
Both test binaries were using about one CPU each. The outer shells were
roughly 34 and 11 minutes old, the gated builds only 4.5 minutes old.
Six others were sleeping outside wow-gate. Its wait directory was empty.

| Check owner suffix | Outer age, approx | Phase | Roster |
| --- | ---: | --- | --- |
| input | 65 min | test waiting | idle |
| next-base | 38 min | test waiting | shell |
| next-result | 21 min | test waiting | idle |
| data | 4 min | build waiting | busy |
| review-code | 3 min | CI waiting | shell |
| core | 2 min | build waiting | busy |

All eight scripts matched the main checkout by SHA-256. The input log had
1,308 waiting lines, 1,303 mentioning heavy priority and zero gate entries.
The next-base and next-result logs had 773 and 440 waits. Holder ages change
every three seconds so string comparison barely suppresses output. An agent
reading that repeatedly would pay for repetitive text. No token saving was
measured. The two status subcommands touch files, probe locks or prune
entries, so diagnosis used process, descriptor, metadata and log reads.

wow-gate orders its own entrants. The earlier check.sh token probes race.
Each new heavy registration makes unwrapped light tests yield. Even after
a free token, contenders can lose it and retry. This explains overtaking
and why a gate queue alone misses the backlog. At the sample MemAvailable
was about 9,000 MiB on the 12 GB system, above 2,500 and 6,500 MiB. The
planned 18 GB may help memory waits. It leaves this ordering problem and
the two-light or one-heavy limit in place.

## Tool and limits

`fleet/build_waits.py` reads same-user Bash wrappers for tools/check.sh
with the matching lock path and script markers on fd 255. It follows
wow-gate to the inner check, reads locked descriptors and distinguishes
admission, token, gate, heavy memory and active build phases. No lock
acquisition or gate status call. A PID of zero on inherited FLOCK entries
makes a holder lookup by /proc/locks alone unreliable here.

A unique roster pane, pane map, session start and inherited Codex thread
or Claude PID support attribution. Tasks use the native ID. This is a
display hint, never routing authority. Other lock paths, wrappers without
the expected Bash layout, orphaned inner processes and restricted or
changing /proc can give incomplete results. Jobs started after the sample
are outside the wait. No agent state, dispatch or scheduler changes.

## Project owner proposal

[Proposed check.sh diff](wezterm-build-waits.patch), tested only in copies.
The source SHA-256 was
`32b2bb6b787ecf595a6d6c2b570f93a5706862be30f1a673338808cdbf9e1611`.

Queue unwrapped callers on a blocking flock before heavy registration.
Only the front caller probes tokens. Keep the turn through gate retries
and release via the inherited descriptor once the gated child holds its
tokens. Later heavy arrivals cannot pre-empt a light already at the front.
Kernel flock does not promise strict FIFO. Already gated and nested builds
must bypass the turn to avoid circular waits. Bound holder diagnostics
to once per minute. No slot, warning, formatting or memory check removed.

For owner review after restart, use a drained queue and consistent script
versions across worktrees and scratch copies. Older callers can still jump
the queue. The proposal assumes Linux fd inheritance through this wow-gate.
Review mixed callers and interruptions before rollout. No live gate change
or actual Zig build was made here.

## Reproduction in the WezTerm checkout

```sh
python3 -B tests/build_waits.py
python3 -B tests/coordinator_loop.py
python3 -B tests/build_queue.py ~/Projects/MeioSimEngine/tools/check.sh ~/.claude/bin/wow-gate
```

The queue fixture copies both scripts under a temporary HOME, uses private
real locks, synthetic memory, short sleeps and stub Zig. Original start
order was a, b, heavy, old. Proposed order was a, b, old, heavy, new.
Two lights overlapped. Heavy waited at 4,000 MiB, then held both slots.
A warning failed the run. The view detected the original wait, admission
and memory phases. The fake fleet covered idle, busy, holds, identity
mismatch, wrapper counting, gate wait, timeout and exit without a ledger
write or mux action. Coordinator loop passed 13 cases with one sandbox-only
skip. No live desktop verification or throughput benchmark.

Final checks passed for all three build view tests and three consecutive
queue reproductions, Bash syntax and ShellCheck error severity on the
patched copy, Python syntax, whitespace and git diff --check. Removing
the seven CLI integration lines in memory reproduced the starting hash of
the pre-existing untracked coordinator.py. Review the untracked files
alongside the wider worktree. No commit or deployment.
