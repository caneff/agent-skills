# `diff-reviewer` on `agy`: Hydrogen XHigh against Neon XHigh

Check 3 of #3142, run 2026-12-21 by `flow/claude/subagent-tiers.md` § Moving a
call site. **Neon won all five pairs**, two of them by a modest margin
according to the judge.

> **Correction, 2026-12-22.** This trial tested the wrong model. Gemini
> Helium was released on 2026-12-18 as the successor to Hydrogen, at the same
> price ([Google](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-helium/),
> [AI Studio changelog](https://aistudio.google.com/docs/changelog)). A probe
> on 2026-12-21 (`agy` 1.6.1) found that `pro` now runs
> `gemini-helium-tiered-xhigh`, while `flash` still runs
> `gemini-4-hydrogen-tiered-high`. The Neon wins below are over Hydrogen,
> not over what `pro` gives today. #3186 is on hold until the five tasks are
> rerun on `gemini-helium-xhigh` and judged against the same Neon reports.
> Hydrogen is not deprecated: it stays on every plan
> ([models doc](https://antigravity.google/docs/models.md)).

## Method

- Five real review tasks from this repo, each with its rendered brief, diff
  capture and reviewed commit. Only #3141 was an `agy` build; the other four
  briefs came from `claude` builds. `render-brief.py` makes both.
- Each task ran once per model, in its own detached worktree:
  `gemini-4-hydrogen-xhigh` (what `pro` resolves to) and `gemini-4-neon-xhigh`
  (what `inherit` gives under a Neon parent;
  `2026-12-18-agy-model-tiers-and-subagents.md`).
- Reports went to a scratch folder and no ledger row was written.
- One `opus` judge per pair read both reports as A and B, shuffled, with model
  names removed, and checked each finding against the code.

## Result

| Task | Axis | Findings, Hydrogen / Neon | Winner | What decided it |
|---|---|---|---|---|
| #3141 | correctness | 5 / 5 | Neon (modest) | Saw that the new re-arm makes an existing no-spin test timing-dependent |
| #3143 | correctness | 0 / 2 | Neon | An unresolvable seam command starts the 30-minute push wait; Hydrogen reported no finding |
| #3132 | correctness | 3 / 5 | Neon (modest) | Led with the empty-sha push that deletes the prod branch; Hydrogen had it as the last clause of another finding |
| #3174 | spec | 1 / 2 | Neon | A rewritten stub narrowed when its step applies; Hydrogen called the split verbatim |
| #3166 | standards | 2 / 6 | Neon | A redundant ternary the diff added; Hydrogen said the diff was lean |

The judges found no false finding in Neon's reports. They called several of its
severities high. In Hydrogen's reports they found no false finding either, but
two wrong clean statements (#3143, #3166).

| | Mean wall time | Input tokens, 5 runs | Output tokens, 5 runs |
|---|---|---|---|
| Hydrogen XHigh | 610 s | 1.65 M | 362 K |
| Neon XHigh | 813 s | 1.31 M | 331 K |

## Limits

- Five tasks, one run each, one repo, one judge per pair.
- The runs used headless `agy -p` with the `diff-reviewer` text as the prompt,
  not `invoke_subagent`. They compare the models, not that launch path.
- Cost against the weekly quota per model was not measured: other sessions
  were spending it at the same time.

## What it means for the call site

`inherit` gives the parent's model. A `flash` worker is Hydrogen High, so its
reviewers get Neon only if the review runs outside `invoke_subagent`, as
`agy -p`. #3003 put that out of scope unless this trial showed Hydrogen XHigh
missing findings, and it did.
