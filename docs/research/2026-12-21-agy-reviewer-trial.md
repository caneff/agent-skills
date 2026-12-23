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
> not over what `pro` gives today. The five tasks were rerun on
> `gemini-helium-xhigh`: see § Rerun on Helium at the end, which replaces the
> conclusion below.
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

## Rerun on Helium

Run 2026-12-22 and 2026-12-23, for #3186. **Helium XHigh won three pairs and
Neon XHigh two**, so Neon's lead over Hydrogen does not carry over to what
`pro` runs now.

Same tasks, briefs and method. The Neon reports are the ones from 2026-12-21,
reshuffled against the new Helium reports, with one new blind `opus` judge per
pair.

| Task | Axis | Findings, Helium / Neon | Winner | What decided it |
|---|---|---|---|---|
| #3141 | correctness | 7 / 5 | Helium (narrow) | A failed `pidfd_open` ended an unbounded wait as a timeout; the judge reproduced it. Neon alone found a timing-dependent test |
| #3143 | correctness | 4 / 2 | Helium (small) | A new test never checks that the grace elapsed. Both found the 30-minute push wait |
| #3132 | correctness | 7 / 5 | Neon (moderate) | The empty-sha push that deletes the prod branch; Helium called the push safe. Helium alone found that a second run of step 1 can push an unchecked sha |
| #3174 | spec | 3 / 2 | Neon (small) | Same two defects; Neon rated the narrowed stub `hard` |
| #3166 | standards | 10 / 6 | Helium (narrow) | Filed a stale docstring Neon only mentioned |

| | Mean wall time | Input tokens, 5 runs | Output tokens, 5 runs |
|---|---|---|---|
| Helium XHigh | 404 s | 1.64 M | 214 K |
| Neon XHigh | 811 s | 1.31 M | 331 K |

Times here are each session's own `duration_seconds`. More of Helium's findings
were judged trivial: 10 of 31, against 3 of 20 for Neon.

Limits, beyond those above: the #3132 Helium run was interrupted when its job
was killed on 2026-12-22, after it had written its report and findings; the
other four were run again from the start. Four of the five margins were small
or narrow, so 3 to 2 shows no clear difference between the models. The one
moderate margin was Neon's, on the most serious defect in the set.
