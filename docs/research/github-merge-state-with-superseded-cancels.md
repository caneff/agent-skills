# What `mergeStateStatus` reads with a superseded cancelled run (#2376)

Read 2026-12-12, GraphQL over the 90 most recently updated open PRs of each
repo. Selected: PRs whose head rollup holds at least one `CANCELLED` check run,
every one of them with a later passing run of the same name and workflow, and
nothing else failing or pending.

- `astral-sh/uv` #23643, #23644, #23701: `CLEAN`, 2 superseded cancels each.
- `astral-sh/ruff` #31760, #31695, #31707 and others, `grafana/grafana` #140326,
  #140339, #140321: `BLOCKED`. The query did not read what blocked them (a
  required review is the likely cause, not verified).

So a superseded cancel does not by itself keep a PR from `CLEAN`, and
`pr_settle.py` needs only to stop counting it as a failed check. No `UNSTABLE`
example turned up.
