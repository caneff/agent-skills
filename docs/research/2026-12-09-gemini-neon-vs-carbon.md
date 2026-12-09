# Gemini 4 Neon xhigh vs Carbon high for our Gemini calls

Question (Chris, 2026-12-09): should our Gemini calls use Neon at xhigh in
place of `gemini-4-carbon-high`? Those calls are the Gemini pass, the weekly
audit and `fresh-eyes`, all through `common/agy_session.py` `MODEL`.

## What was read

- `agy models` (2026-12-09): `gemini-4-neon-xhigh` is offered on this
  account. Carbon's highest level is `high`.
- Antigravity docs, [Choose a model](https://antigravity.google/docs/models.md):
  - Neon is the default model and the default Orchestrator planner.
  - Neon's context window is up to 512K tokens.
  - Neon and Carbon are both listed for "maximum reasoning depth" work.
- Antigravity docs, [Plans](https://antigravity.google/docs/plans/):
  - Neon, Carbon and Hydrogen draw on one shared Gemini quota on Pro.
  - Quota "correlates with the amount of work done by the agent".
- [Introducing Gemini 4 Neon](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-neon/)
  (Google, 2026-11-18). This is the vendor's claim:
  - Neon at high costs 32% less per task than Carbon.
  - Neon writes more secure code than Carbon (AutoBaxBench).
  - Neon scores 90.5% on SEC-bench Pro, against Carbon's 88.2%.
- [Artificial Analysis, Neon vs Carbon](https://artificialanalysis.ai/models/comparisons/gemini-4-neon-vs-gemini-4-carbon)
  is the independent, like-for-like source. The table below is from it.
- [Metarix](https://metarix.io/gemini-4-neon-benchmarks) and
  [ToolColumn](https://www.toolcolumn.com/learn/gemini-4-neon-vs-gemini-4-carbon)
  give secondary readings:
  - Neon is slow to first token (about 57 s at xhigh).
  - Neon is verbose: xhigh costs about 1.7× high per task, for about one
    index point.
  - Google's guide still names Carbon for security audits and formal proofs
    "when a faster model stalls".

## Artificial Analysis, same harness

| | Neon xhigh | Neon high | Carbon high |
| --- | --- | --- | --- |
| Intelligence Index | 62 | 60 | 60 |
| FrontierCode-AA 2.0 | 44.4% | 43.3% | 40.6% |
| Terminal-Bench 4.1 | 65.2% | 63.6% | 66.2% |
| HLE-Diamond | 71.3% | 68.4% | 69.1% |
| CritPt v2 (hard) | 60.5% | 59.0% | 69.0% |
| Cost per task (USD) | 6.44 | 3.74 | 7.76 |
| Time per task (min) | 25.2 | 14.7 | 31.4 |

## Reading

- Neon xhigh is ahead of or level with Carbon high on everything but two
  rows. Carbon leads on Terminal-Bench by 1 point and on hard physics
  (CritPt) by 8.5 points. Neither row is our workload, which is code review
  and finding contradictions in prose.
- Neon xhigh costs about 17% less per task and is about 20% faster than
  Carbon high. Quota tracks work done, so Neon xhigh should draw no more of
  the shared weekly quota than Carbon high. That is an inference: nothing
  measured our quota per call.
- Neon high gives most of that gain at about half of xhigh's cost.
- Context: `agy_session.MAX_TOTAL_BYTES` is 1,150,000 bytes, about 300K
  tokens of English. That fits Neon's 512K window.
- Blind to: our own finding quality. No benchmark here is "Gemini reviews a
  Claude-written PR". The first few Neon runs of the pass or `fresh-eyes`
  are the real measurement.
