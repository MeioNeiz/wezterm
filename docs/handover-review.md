# Handover review, 19 December 2026

**24 cases, 9 passed, 15 failed** at 00:54 UTC. The failures reproduce the
open issues below. One malformed record can hide both providers. A missing
pane map can make busy work appear safe to hand over. Treat incomplete
discovery as unknown and block recovery until ownership is clear.

Run `python3 -B tests/handover_live_cases.py -v` from this checkout on Linux.
Append `LiveCases.test_NAME` for one case, using the name in the table.
Tests assert the safe outcome and exit non-zero on a regression. They reuse
`tests/fleet.py` with temporary homes, disposable pseudoterminals, synthetic
registries and rollouts, and a simulated mux. The picker case uses `script`
and Linux WezTerm's `ls-fonts` to run the real Claude hook and Lua functions.
No live GUI, provider service or trusted hook installation was exercised.

## Recognising agents

Blockers can hide active work or allow two owners. High severity issues can
misreport activity or disrupt recovery. Locations refer to the working tree
at the test run.

| Severity | Reproduction and observed result | Location and recommended fix |
| --- | --- | --- |
| Blocker | `broken_registry_neighbour` puts truncated JSON in `sessions/0.json`. Both busy agents vanish from roster, peers, snapshot and live digest rows. | `bin/cc-roster:166-181,299-306` feeds every file and Codex to one jq and ignores the error. Parse files independently, keep valid rows and signal an incomplete scan to recovery callers. |
| Blocker | `bad_codex_projection` puts `[]` in `live/13.json`. The roster exits 1 and peers returns an empty success. | `fleet/codex_fleet.py:115-122` indexes a list as a record. Validate each object's shape before indexing. Propagate roster failure from `bin/cc-peers:134-148` instead of reporting an empty fleet. |
| High | `duplicate_codex_map_in_roster` adds a newer map for pane 13 to the UUID registered on 11. Both roster and digest place it on 13. | `bin/cc-roster:171-177,192-194,243,272` drops the validated pane and selects by mtime. Preserve the verified Codex pane through the join. |
| High | `recycled_claude_pid` points a Claude registry row at Python. The roster counts it as live even though the delivery guard rejects it. | `bin/cc-roster:189,240,271` checks only PID existence. On Linux check the executable as in `fleet/codex_fleet.py:417-420` and reject processes born after the session started, allowing for clock precision. |
| High | `orphaned_claude_hook_in_picker` exits after a working hook without SessionEnd. The roster is clear but LEADER+w counts a zsh pane as a fresh chat. | `fleet/picker.py:80-86` emits inactive hints only for Codex. `wezterm.lua:4997-5004,5034-5039` counts a lone Claude record. Suppress the matching orphan after a complete digest confirms exit. Preserve live registrations and handle missing evidence separately. |

## Transfer and recovery

| Severity | Reproduction and observed result | Location and recommended fix |
| --- | --- | --- |
| Blocker | `codex_missing_map_blocks_recovery` and `unmapped_busy_claude_blocks_recovery` remove a busy source's map. Both UUID transfers paste a brief. | `bin/cc-handover:175-190` uses pane `-` for offline sources. `fleet/codex_fleet.py:109-112,521-529,575-581` treats an unmapped source as stopped. Check process identity independently of routing, reject a live unmapped row and repeat under the transfer lock. |
| Blocker | `claude_restarts_while_pending` changes the registry to busy without a hook. `stopped_codex_restarts_while_pending` starts a turn after a transfer from disk. Both claims succeed. | `fleet/codex_fleet.py:625-634` skips offline or moved origins and checks only hook seconds for Claude. Recheck every UUID across panes, including registry status and activity clocks, before accepting. |
| Blocker | `running_claude_resume` and `claude_source_replay_after_acceptance` launch the same Claude UUID while open or after transfer. | `fleet/codex_fleet.py:444-470` checks liveness and reservations only for Codex. Guard both providers at the two native checks in `bin/cc-spawn:215-218,488-490`. Preserve the verified wait for exit in `--replace`. |
| High | `cold_claude_resume` sets an expired context and removes the Claude row. Direct resume still launches. | `fleet/codex_fleet.py:469-470` only checks provider identity. Require valid warmth from context expiry or saved activity, otherwise use a fresh brief. |
| High | `held_codex_restore` saves a held thread, ends it and runs bulk restore. The mux receives a resume and continuation prompt. | `bin/cc-restore:137-145,205-227` omits holds. Skip held IDs before reserving a restore and recheck before launch. |
| High | `cold_claude_coordinator_restore` restores a cold Claude lead. The new session gets no claim token and cannot succeed the recorded UUID. | `bin/cc-restore:228-238` takes the legacy path at `bin/cc-handover:515-543`. Select explicit `--claude` for ledger leaders so `fleet/coordinator.py:191-194` can follow an accepted transfer. |
| High | `worker_successor_stopped_before_reporting` transfers an adopted worker, then loses both panes before the first successor report. Status requests reconciliation but `resolve --stopped` refuses it. | `fleet/coordinator.py:337-343` treats any transfer file as pending. Follow accepted receipts via `successor` at lines 143-152. Check the final UUID, panes and outstanding reservations before allowing a documented resolution. |

## Verified controls and next steps

Two concurrent fixes passed on retest. `duplicate_codex_map_cannot_redirect`
originally sent to pane 13. The identity check at `fleet/codex_fleet.py:413-416`
now blocks delivery. `unnamed_codex_in_review` now lists the unnamed terminal
via `fleet/coordinator.py:47-54,398-401` without granting routing authority.

The other seven passing cases cover mixed active visibility, stale Codex
birth ticks, both directions of leadership transfer, cold Codex takeover
with the original assignment, accepted Codex replay refusal and a single
warm restore of the successor. Fix discovery and source validation first,
then rerun the suite after changes to recovery. Runtime changes belong to
wezterm-coord.
