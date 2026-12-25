# Ablations

> The `review_ledger.py escapes` measure named below was deleted with #3278. The
> dated records stay as written; a new ablation needs a new measure first.

One review component was switched off at a time, and kept only if
the review ledger showed bugs escaping without it. The loop has been dormant
since 2026-11-14: removals are Chris's weekly ruling from
`flow/harness_cost.py` (#2853). Each ablation is a section
here whose heading ends in its state, `running` or `ended`. This is a dated
record: both ablations below are ended, and the Codex pass was removed on
2026-12-05 (#2267), so its gate script and switch file no longer exist.

## Codex pass — ended

- **Switched off again, 2026-11-13, by Chris's ruling** ("lets totally disable
  codex review now"): `~/.config/agent-skills/codex-reviews-off` is back, so
  `implement/codex-usage-gate.py` answers 20 to every launch — the implement
  lane's pass, `implement-spec`'s pass and the `--audit` launch. This is not a
  new ablation: no decision rule, no burn count; it stays off until Chris says
  otherwise. Skip rows still take `--skip-reason ablation` (the reason the
  kill switch maps to, `implement/SKILL.md` § The Codex pass).
- **Ended:** 2026-10-11 by Chris's ruling: the Codex pass stays in the wave,
  and `~/.config/agent-skills/codex-reviews-off` is removed. The escapes table
  did not decide it. In `skills` its matches were dominated by two commits
  whose subjects contain "fix" (`82f5d39f`, the #1401 redesign, and
  `c608dced`, #1467), and tickets where Codex ran matched at the same rate as
  tickets where it was skipped.
- **What decided it:** the ledger's record of the pass when it ran. 168 runs
  on 131 tickets produced 95 findings on 42 tickets, every one marked
  `unique`; of the 29 with a recorded outcome, 10 were fixed, 1 filed, 14
  leftover and 4 disputed. The other 66 have no disposition line. Read from
  titles and outcomes on 2026-10-11, not from the PR diffs.
- **Ledger:** 60 `codex-gate` skip rows that named the kill switch in free
  text were rewritten to `ablation` the same day (#1481).

- **Off:** the Codex pass of the review wave, on every PR. The three review
  axes run as before.
- **Mechanism:** the kill-switch file `~/.config/agent-skills/codex-reviews-off`
  (#1354), read by `implement/codex-usage-gate.py`, which then exits 20 with
  `codex reviews off by Chris's ruling`. A worker appends its ledger skip row
  with `--skip-reason ablation` and names the printed line in the PR body.
  Removing the file ends the ablation.
- **Started:** 2026-10-04, by Chris's ruling (option a). It runs for three
  closed burns or drain runs.
- **Why this one:** on 2026-10-04 no PR ran the pass anyway. Of eight merged,
  six were under the size threshold and two hit the 70% reserve ceiling.
- **Measure:** `python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py
  escapes --repo-dir <checkout>`; the component is the Codex pass's
  `ablation` skip rows.
- **Decision rule:** keep the Codex pass if the table attributes any escape to
  it, and delete it from the wave otherwise. Read each listed escape first, as
  below. The controller brings Chris the table; Chris rules.

## Standards axis on small PRs — ended

- **Ended:** 2026-10-04 by Chris's ruling, "i dont want to test this one standards always on",
  before any burn closed with the table. The standards axis runs on every PR.

- **Off:** the standards axis of `/multi-axis-code-review` on a PR under the
  #1357 size threshold. The other two axes and Codex run as before. A PR at or
  above the threshold runs all of them.
- **Started:** with #1401's landing. It runs for three closed burns.
- **Measure:** `python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py
  escapes --repo-dir <checkout>`; the component is `standards:ablation` in its
  table. A skipped run is recorded in the ledger by `append --type standards
  --skip-reason ablation`, so the count has something to attribute to.
- **Decision rule:** after the third closed burn, keep the standards axis on
  small PRs if the table attributes any escape to `standards:ablation`, and
  delete its run from the small-PR path otherwise. The controller brings Chris
  the table and the rule's answer; Chris rules, and the heading becomes `ended`.
  Read each escape the table lists before answering: it is matched by a commit
  subject (a fix, a bug, a regression) and a `git blame` of the lines it
  changed, so a false match is possible and one is not a reason to keep.

### Log

One line per closed burn: date, run id, small PRs that skipped the axis,
escapes attributed so far.
- 2026-10-04, burn-trs-2026-10-04 (twitch-rules-scroller): 1 small PR skipped the axis (#608); 0 escapes attributed so far.
