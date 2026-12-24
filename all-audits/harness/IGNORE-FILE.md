# Ignore File — recording a rejected finding

A sweep re-raises the same finding every time it runs unless the decision to
reject it lives somewhere the audits actually read. `.audit-ignore.md`, at
the root of the repo being audited, is that home. Opt-in per repo: a repo
with no such file gets exactly today's sweep, nothing more.

## Location

`.audit-ignore.md` in the root of the audited repo — the repo carries its own
rejections, so they travel with clones and don't live in this skills repo.

## Format

One entry per rejected finding, a `###` heading naming the finding in a line,
then `- key: value` fields:

```
### <finding, one line>
- reason: <why it was rejected>
- date: <YYYY-MM-DD>
- audit: <name of the audit that raised it>
- adr: <path or URL> (optional — only when the rejection is a standing
  architectural decision with its own ADR)
- match: <audit> <category> [<path glob>] (optional, repeatable — see
  § `match`)
```

Example:

```
### god object in solver.py
- reason: intentional single-file oracle, see ADR
- date: 2026-01-15
- audit: dead-code
- adr: docs/adr/0009-solver-shape.md
```

## `match`

A `match` line makes the driver drop findings itself instead of trusting the
audit to obey the prose. Add one only when the rejection covers a whole
category, or a category under a path. A rejection of one finding stays prose:
a `match` would take its neighbours with it.

```
### cut reason comments as inferable-why
- reason: each says why a value or rule is there
- date: 2026-11-04
- audit: comment-audit
- match: comment-audit inferable-why
```

- The parts are the audit's name, the row's `category`, and optionally a glob
  on the row's `file`, separated by spaces. A row is dropped only when every
  part given equals its own value. In the glob `*` also crosses `/`, so
  `live/*` covers everything under `live/`.
- An entry may carry several lines, one per audit and category.
- Rows in a bucket the audit keeps as non-actionable (comment-audit's `keep`
  and `load-bearing`, say) are never dropped. Each audit's list is its
  `kept_buckets` in `all-audits/audits_data.py`.
- The driver filters each audit's `findings.jsonl` before the audit record is
  built. Dropped rows move to `findings.ignored.jsonl` beside the log, each
  with the heading of the entry that dropped it, and the record counts them
  apart from the audits' own `suppressed`. The sweep numbers are read from
  the filtered logs. The audit's HTML report stays as the audit wrote it.
- A line that does not parse, names an audit the sweep does not know, or sits
  inside a code fence drops
  nothing and is listed in the sweep's output and the audit record. A `match`
  that drops nothing is silent.
- Prose is never matched. An entry with no `match` line reaches the audit
  through its prompt only.

## New evidence

A ruling (an ADR included) or an entry here is a reason to keep a thing, and
it can go out of date. An audit may question one only with evidence the ruling
did not weigh. The finding names the ruling, its date and the new evidence.
Without new evidence the entry holds and the finding is dropped, so sweeps do
not raise settled questions again. A `match` line still drops its rows as
the `match` section above says, new evidence or not.

When the user hears the evidence and keeps the ruling, add that evidence to
the entry's `reason` and move its `date`: it has now been weighed.

## Reversing a rejection

The file is hand-edited, not generated. Delete an entry and the finding is
back in scope on the next sweep — that's the whole undo mechanism.

## How it reaches the audit

Every audit in a sweep runs as its own non-interactive `claude -p` process
that never reads this skill's instructions, which is why `driver.py`
already appends a whole-repo scope override to each audit's prompt (see
`audit_prompt()` in `all-audits/audit_run.py`). When the audited repo has an
ignore file, its raw contents ride along on that same prompt, appended after
the override — not instead of it. The prompt is not filtered per audit: every
audit sees the whole file, `match` lines included. The one filter is the
driver's own, on the logs (§ `match`).
