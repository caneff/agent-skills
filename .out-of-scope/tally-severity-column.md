# A severity column in the review-axis sidecar tally

The sidecar tally (`tally_review_axes.py --sidecars`, deleted in #3085) reported raised, fixed, disputed, filed and undisposed findings per repo and axis. It did not split them by severity (`hard` versus `judgement`). The review ledger (`multi-axis-code-review/review_ledger.py report`) is the one rollup now, and it weighs severity itself.

## Why this is out of scope

The tally existed to answer one question: whether each review axis earns its cost. Severity does not change that answer. The ticket asking for the column (#864) was a reviewer's suggestion, and no one asked the tally a severity question since. Anyone who needs it once can run a `jq` pass over the sidecar files, which carry the field.

## Prior requests

- #864 — "tally_review_axes.py --sidecars: surface severity (hard vs judgement) in the per-axis table"
