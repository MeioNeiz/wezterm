# Fleet context policy and evaluation

19 December 2026. All thresholds are **provisional operating margins**.
They are independent of native compaction. They do not predict reasoning quality.

## What is measured

* Codex CLI 0.179.0. A completed [PostModelRequest](https://developers.openai.com/codex/hooks/)
  has an attempt count. Use its total only with the effective window reported
  for the same turn and model. A verified local rollout also gives
  `token_count.info.last_token_usage.total_tokens` and `model_context_window`.
  The app server schema has `last.totalTokens` and `modelContextWindow`.
  Schema availability alone supplies no live sample. Never sum requests,
  include thread or turn totals, infer tokens from a bill, or use the API
  model card as a denominator. A model or window can be unknown.
* [Claude Code](https://code.claude.com/docs/en/statusline#context-window-fields).
  Use the last input plus cache creation and cache reads once each. Leave
  output out. Display the reported percentage separately. Current versions
  can calculate it against an auto-compact limit smaller than the reported
  full window. A percentage multiplied by full capacity is therefore unsafe
  as an exact count. Empty or zero current usage clears the measurement.
* Historical evidence in [astra-workflow](../research/questions/astra-workflow.md)
  and [local observations](../research/sources/local-astra.md) covers ten
  sources, 24 findings and 167 counts in four high-effort tooling threads.
  All used 258,400, consistent with the local catalogue's 272,000 at 95%.
  [Astra's API specification](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
  describes a different surface. Use local events even if the catalogue changes.
* On a later read-only replay of the same growing threads, 190 counts had
  that window. 188 matched a distinct preceding request. Two repeated a
  previous count without another request. Ignore such duplicates for
  freshness. Zero native compactions were observed. The live fleet board and
  JSON agreed on idle 21%, 57%, 23% and an active coordinator at 63%.
  The live receiver subsequently reported a coordinator budget in its own
  checkout. No thread was restarted or prompted to collect observations.
* A later audit of the continuing tooling coordinator found two natural
  compactions. At 02:37 UTC, 389 of 393 counts paired with a request. The
  effective window stayed at 258,400. The last paired count before each
  compact and first paired count after it were 245,181 to 19,470 and
  245,076 to 20,322. The second sequence included an intermediate 26,434
  between `compacted` and `ContextCompaction`. It did not match the preceding
  request. The observation fixture checks that it stays hidden. Both
  compactions retained the tooling UUID and leadership. The observations
  establish recovery of telemetry, with no score for reasoning quality.

## Local replay

Run `python3 -B tests/context_eval.py` for the policy matrix. Append one
or more native UUIDs from this checkout for the read-only numeric audit.
The count increases as sessions proceed. The following replay fixes the
task and varies utilisation at 25%, 50% and 70%. Claude rows are synthetic
window examples with percentage and token fractions aligned. The local
Claude hook also acts on its reported percentage when that is higher.

| Provider, model and window | Role | Save, handover, urgent in tokens | Stage at 25%, 50%, 70% |
|---|---|---|---|
| Codex GPT-6.3 Astra 258,400 | Lead | 116,280 / 155,040 / 200,000 | quiet, save, handover |
| Codex GPT-6.3 Astra 258,400 | Worker | 142,120 / 180,880 / 219,640 | quiet, quiet, handover |
| Claude Opus 4.6 1M | Lead | 120k / 160k / 200k | urgent, urgent, urgent |
| Claude Opus 4.6 1M | Worker | 150k / 200k / 250k | urgent, urgent, urgent |
| Claude Sonnet 4.6 200k | Lead | 90k / 120k / 150k | quiet, save, handover |
| Claude Sonnet 4.6 200k | Worker | 110k / 140k / 170k | quiet, quiet, handover |
| Codex unknown 100k | Lead | 40k / 55k / 70k | quiet, save, urgent |
| Codex unknown 100k | Worker | 45k / 60k / 75k | quiet, quiet, handover |

The earlier lead checkpoint reserves room to reconstruct ownership, inspect
a failed result and verify it. The existing Claude worker caps dominate on
large windows. Treat them as conservative and revisit if they cause churn.

### Configuration

Optional private file `~/.claude/fleet/context-budgets.tsv`, one row per
exact provider, model ID and role. The final three fields are increasing
integer percentages from 10 to 90. Use literal tabs. No installation needed.

```text
codex	gpt-6.3-astra	coordinator	45	60	80
codex	gpt-6.3-astra	worker	55	70	85
claude	claude-opus-4-6	worker	55	70	85
```

The smaller of percentage and token cap wins. Lead caps are 120k, 160k
and 200k. Worker caps are 150k, 200k and 250k. Invalid entries use defaults.
See [policy](../fleet/context_budget.py). Role comes from the checkout's
leader UUID. A damaged or mismatched ledger reports an unknown role, reserves
the lead margin and prevents automatic transfer. Unknown models default to 40/55/70 for leads and 45/60/75 for
workers. No valid count and window means no automatic transfer. A checkpoint
warning does not grant permission to open a tab.

## Quality evidence and choice of model

* [OpenAI's GPT-5.4 evaluation](https://openai.com/index/introducing-gpt-5-4/)
  reports Graphwalks BFS at 93.0% through 128k and 21.4% in the 256k to 1M
  band. Its eight-needle MRCR falls from 86.0% at 64k to 128k to 79.3% at
  128k to 256k. These are earlier-model graph reasoning and retrieval results.
  They cannot establish an Astra threshold.
* [Anthropic's Opus 4.6 system card, figure 2.18.1.A](https://www-cdn.anthropic.com/0816a4f29610cb87da10f40c6f78b499a7bf722f.pdf#page=32)
  reports 93% at 256k at max effort. [Anthropic reports 76% at 1M](https://www.anthropic.com/news/claude-opus-4-6)
  on eight-needle MRCR. High retrieval scores still allow missed constraints.
  Different length bins, effort and harnesses preclude a provider ranking.
* Follow the [reasoning guidance](https://developers.openai.com/api/docs/guides/reasoning)
  and [Claude model controls](https://code.claude.com/docs/en/model-config).
  Use Astra high for coordination, debugging and integration review.
  Try medium on repeatable checks. Escalate to xhigh or max only for a
  demonstrated miss. On Claude, try Sonnet at medium for bounded edits
  and Opus at high for complicated design or independent review where
  supported. Keep model, tools and task fixed when comparing effort.
  These are choices to test. No defaults or account settings were changed.

## Recovery and the next matched trial

Continue in place for short, coherent work. [Native compaction](https://developers.openai.com/api/docs/guides/compaction)
keeps a thread and its role. Preserve a pre-compact checkpoint, clear the
old count and reread outstanding assignments. A fresh handover has a new
identity and a reread cost. Prefer it at a clean boundary, when ownership
changes or when a lengthy history has become misleading. Reserve, read,
accept, then claim. A missing receipt means stop. Compare with
[Anthropic's guidance on compaction and structured notes](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents).

The isolated tests compare state recovery through a simulated compact
event and fresh receiver on the same unfinished queue. They check role,
attempt identity, holds, missing outputs, scope changes, duplicate sends
and independent verification. They do not grade model-generated summaries.

For a blind trial follow the [comparison plan](../research/questions/astra-workflow.md).
Use identical picker, ownership and handover fixtures at 25/50/70% with
evidence positions balanced. Compare continued, genuinely compacted and
fresh sessions against the same hidden decisions. Record model, effort,
observed window, input, cached input, output, elapsed time, retries, missed
holds, unsupported claims and interventions. Separate any trial without an
actual compact event. No paid sweep or additional model sessions were run
for this evaluation. Relative local reasoning quality, effort gains and
the effect of native compaction remain unmeasured.
