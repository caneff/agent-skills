# Sidecar, completion marker and `append`

**Alongside the prose, each reviewer also writes a sidecar** so counting a
finding stops needing an LLM pass over prose (#855, #854): "Also write
`<dir>/findings-<axis>-<n>.jsonl`, one JSON object per line, one line per
finding: `{"id": "<letter+ordinal>", "axis": "<axis>", "severity": "hard"
or "judgement", "file": "<path>", "title": "<short title>"}`; a correctness
line also carries `"rating": "CONFIRMED"` or `"PLAUSIBLE"` (#1230): the rating
the brief asks for decides how hard to look at a bug, and a verifier reads it
from the sidecar instead of from prose. `implement/fix-check.sh` refuses a
correctness line without one; the other axes have no rating field. Assign each
finding a stable id — the axis's first letter (`S` standards, `P` spec, `C`
correctness) plus a per-report ordinal, e.g. `S1`, `P2`, `C3`; an
over-engineering cut instead takes its own `OE1`, `OE2`, … series, still
under `axis: "standards"`. A wave's ids are bare; a second round continues them
(§ Running a second round).
Cite the same id in the prose report next to each finding, so a reader can join the
two. A partial write costs a re-run of the reviewer, not a silent loss:
`implement/fix-check.sh` refuses the PR on a line that is not a finding line with
an id, naming the file and line. Two readers may skip such a line.
`review_ledger.py` (`append`, `harvest`) skips one that is not a JSON object, or
that lacks `id`, `severity`, `file` or `title`, records it as skipped, and marks
that file's findings `unknown`. The review-axis tally
`multi-axis-code-review/tally_review_axes.py` skips one without a record. No cost
tracking: never add tokens or wall-clock to this line,
in the sidecar or the prose. Write the sidecar on every run, an empty file
when it found nothing, and then create the empty file
`<dir>/findings-<axis>-<n>.done`, the completion marker."

**Why the sidecar is written on a clean run too, and the completion marker**
(#1257, #1401): `implement/fix-check.sh` passes a PR only when every review
that ran left its sidecar beside its `findings-<axis>-<n>.done` marker, so a
clean round that left no file is refused at "PR up". A sidecar alone cannot
show the reviewer finished: an empty one is what a reviewer that crashed
before writing leaves behind, and a truncated one reads as a shorter list.
The marker is written by the reviewer once the sidecar is complete. The same
check refuses a review whose sidecar has no ledger row for the ticket (#1527):
the `append` below is what writes it, and a skip row does not count. The row
records the sha256 of the sidecar it read (`sidecar_sha256`, #1555), and the
check wants one matching the sidecar on disk: a wave that rewrote the sidecar
re-runs `append`, and a row from an earlier dispatch does not pass for it,
except when the new sidecar is byte-identical to the old (an empty one both
times). The safe direction stays: an absent sidecar is refused, because it
cannot be told from a reviewer that never ran, unless the ledger records
that review as skipped.

**Every review ends with `append`** (#1268; this is the one home for the rule,
and the `diff-reviewer` definition points here). Once its sidecar is
written, each axis reviewer runs, from any directory:

```
python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py append --repo <repo> --ticket <n> --type <axis>
```

`<repo>` is the review cache's directory name (the `<repo>` of `<dir>`), `<n>`
the ticket, `<axis>` `standards`, `spec` or `correctness` (a `standards` append
also writes the `OE` findings' row). It writes the ledger row for that run,
cost read from the reviewer's subagent transcript up to that call. Its
findings' outcomes are `unknown` then, since no dispositions exist yet;
`review_ledger.py harvest` joins them from the dispositions sidecar, and the
controller runs it in the closing report
(`implement-spec/references/finish.md` § The closing report). It exits non-zero,
naming what is missing, when the findings sidecar is absent, and then writes
nothing. An axis whose subagent transcript cannot be attributed or has no usage
is still appended, its cost marked `unknown` with the reason (#1374); `report`
counts it beside the known costs, never as zero. A refusal is reported, never
skipped: the reviewer puts the command's stderr on the first line of its
summary, and the caller repeats it in its own report. An `append` that never
ran leaves a row only if a spec run's closing report runs `harvest` while the
sidecar still exists: that `harvest` writes one per axis sidecar, costed from
the reviewer's transcript (`unknown` when none can be attributed, never
zero), and rebuilds it on every later `harvest`. A sidecar is pruned after 13
days, and a review outside a spec run has no closing report, so that row is gone.

**The Standards reviewer also writes the rules it wanted** (#2422):
`<dir>/rules-wanted-<n>.jsonl`, one line per rule it looked for and did not
find, each with the hunk that prompted it. They are not findings: no
disposition and no ledger row. The prune in [`capture.md`](capture.md) never deletes one that holds a line. A
candidate becomes a standard only on its second occurrence
(`docs/agents/process-redesign.md`, the "7. Learn" row). No reader counts them
yet: caneff/second-brain-v2#175 adds it to the weekly retro.

**A witness check ends with one `append` per mutation** (#1270). The script
under *Isolation* in [`witness.md`](witness.md) runs `review_ledger.py append --type witness-mutation`
(`call-site-mutation` for a call passed `--call-site`, `worker-mutation` for one passed
`--worker`) once per call, with `--status-file` (an `append` takes no hand-written
`--outcome`, #1969), reading the outcome its report wrote for that mutation and the wall clock
the script timed itself, before it removes them. The row
holds the outcome `red`, `green` or `unknown` and no tokens, which stay with the
correctness row. An `unknown` stays `unknown`. A refusal is reported like the
review's own: the script exits 4 and the reviewer puts the stderr on the first
line of its summary.

## Running a second round

A second round is a review of the same ticket after the first one finished:
an axis that was wrongly skipped on landed commits, or a re-read after a large
fix. Render each axis's brief with `--round 2`
(`--round 3` for a third) and give the `Agent` call a description containing
`round 2`, which is what `review_ledger.py` reads to attribute the run's cost to
its round. Name nothing by hand:

- **Files.** The report, sidecar and marker take the `-r2` suffix:
  `review-<axis>-<n>-r2.md`, `findings-<axis>-<n>-r2.jsonl`,
  `findings-<axis>-<n>-r2.done`. The ledger line in the brief is
  `review_ledger.py append ... --type <axis> --round 2`, so run it as printed.
- **Ids continue** (Chris, #1549). Round 1 ending at `S11` starts round 2
  at `S12`; it never restarts at `S1`, since a disposition or a ledger row
  finds its finding by id and two findings with one id on one ticket are
  confused. The renderer reads the earlier rounds' sidecars and puts each
  series' first id (`S` and `OE`, `P`, `C`) in the brief. It refuses an earlier
  round whose sidecar or marker is missing or holds a line with no id, never
  reading it as "start at 1"; `--first-id S12 --first-id OE3` states every
  series then.
- **Dispositions** go in the same `dispositions-<n>.jsonl`, one line per id,
  the ids being unique across rounds.
- **The ledger needs nothing else.** A `-r2` sidecar with continued ids lands as
  a `round: 2` row (`review_ledger_round_test.py`, the #1448 case), so `harvest` and
  `append --round 2` both join it to the dispositions file.
