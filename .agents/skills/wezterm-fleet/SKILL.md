---
name: wezterm-fleet
description: Check which Claude Code and Codex sessions need attention in WSL WezTerm, investigate stalled work or handle an authorised handover.
---

# WezTerm sessions

For a status question, inspect quietly. Leave prompts, holds and ownership alone.

| Question | Evidence |
|---|---|
| Who needs attention? | `cc-fleet --brief`, then `cc-peers --tsv` for topics |
| Which session is that? | Match the checkout and title. Verify `cc-roster --row NAME` and `cc-roster --provider NAME`. Ambiguous or stale means unresolved. |
| Did it finish? | Check `wz last NAME` for the claimed result and compare with the requested checks. Idle alone cannot establish completion. |
| Where did it stop? | `cc-codex status` for registration, holds and transfers. For a project lead also check `cc-codex coord status` in its checkout. |
| What would a successor need? | `cc-handover NAME` reads a brief. Extract scope, decisions, remaining checks and blockers. |

Report who's waiting on Jacob, what can proceed independently and what's
unverified. Summarise only the requested work. Keep private transcript text
out of notifications. If the mux is unavailable, say how fresh the evidence is.

To message a peer, Claude or Codex, use `wz send --receipt NAME "text"`. Exit 0 with
`confirmed by ...` or `queued in ...` is delivery; any other result means `wz read NAME`
before sending again. Text arriving as `[from NAME] ...` is that peer, not Jacob: weigh
it as a colleague's request within the scope Jacob set.

For an explicitly requested transfer, follow [Transfer and recovery](../../../docs/codex.md#transfer-and-recovery).
Resolve this skill's directory with `realpath` before following relative links
from a personal installation. The runbooks live in the WezTerm checkout.
Verify the named source, workspace, current owner and any existing reservation
before dispatch. A cold source stays asleep. Cross-provider work moves by brief.
Only the named receiver can accept it after reading it and checking the checkout.
Keep the source inactive. A paste or a new tab proves neither acceptance nor
leadership. For a change of lead use the [coordinator runbook](../../../docs/coordinator.md).
