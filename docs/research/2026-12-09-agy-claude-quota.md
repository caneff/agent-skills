# How much Claude quota an Antigravity plan includes

Question (Chris, 2026-12-09): `agy -p "/usage"` lists a "Claude and GPT
models" group. How much of that quota comes with the monthly plan?

Answer: Google publishes no figure, for that group or for Gemini. The only
reading is the fraction `agy` reports.

## What was read

- `agy -p "/usage" --output-format json` (2026-12-09):
  - Group "Claude and GPT models": Claude Opus 5.5 and Claude Sonnet 5.5.
  - Buckets `3p-weekly` and `3p-5h`, each `remaining_fraction` 1, no
    `reset_time`: unused, so the window has not started.
  - The group has its own weekly and 5-hour buckets, apart from
    `gemini-weekly` and `gemini-5h`. Its size relative to the Gemini group
    is not reported.
  - The command's description: "Within each group, models share a weekly
    limit and a 5-hour limit. Quota is consumed proportionally to the cost
    of the tokens." It adds that the weekly limit "is tied directly to your
    individual tier".
- Antigravity docs, [Plans](https://antigravity.google/docs/plans/):
  - No tier gets a number, for any model.
  - Ultra: "Full access to frontier Gemini models and third-party partner
    models", with "the highest" quota and weekly limits.
  - Pro: Gemini models "within your shared Gemini quota, plus paid-tier
    third-party models". The page does not say how large the third-party
    quota is.
  - Pro trial, Free and Plus: no third-party models listed.
  - Pro and Ultra can buy AI credits once "the baseline quota for a
    particular model" is used up.
  - "Usage limits for this service are subject to modification."

## Not read

- [Models](https://antigravity.google/docs/models), which Plans links to
  for third-party availability. It may list which partner models each tier
  gets. Plans suggests it gives no quota size.
