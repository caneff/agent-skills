# A typed repo manifest (.agent-repo.toml) in place of AGENTS.md keys

A repo's machine-read facts (`**Seam**`, `**Narrowed**`, `**Blind to**`,
`**Slice**`, and the extra-run rules) stay as keys in the `## End-to-end seam`
section of its `AGENTS.md`. They don't move to a schema-checked TOML file.

## Why this is out of scope

A Gemini fresh-eyes review on 2026-12-15 proposed the manifest on the grounds
that Markdown scraping kept failing. Every cost was measured on 2026-12-15:

- **Parse failures.** There were about 17 in October and November, from two
  causes. Some repos' seam sections were prose without the keys; they now
  declare them. `closing_ticket.py` quoted the whole `**Seam**` bullet as the
  command, which #2049 fixed on 2026-11-28. There have been none since
  2026-12-01. `selector_check.py command` exits 0 for all 15 repos in
  `~/src` that have a seam section. A broken section fails loudly: the
  resolver exits non-zero and nothing runs.
- **Model calls.** Drain's extra-run judge (`drain/drain_seam.py`,
  `extra_runs_owed`) made one `claude -p` call per merge, 67 calls from
  2026-12-02 to 2026-12-11, all in sudokupad-scripts. All 67 named
  `npm run test:live:changed`, which that repo declares for every change, so
  it was never a condition to judge. That repo's ticket moves the command into
  its per-change command. The one real rule, `npm run test:tampermonkey`,
  fired 5 times. It hangs on which header lines a diff changes, so neither a
  TOML field nor a path pattern would replace the judge for it. The logs
  don't record tokens.
- **Fixtures.** The section-reference fixtures (since inlined into one pytest file) held 89 files, not
  about 160. They test `§` cross-references, which a manifest would leave
  untouched.
- **Churn.** In December the parser code changed only to add the `**Slice**`
  key (#2601) and for the ratchet splits. No fix was needed.

A manifest would also give `AGENTS.md`'s readers a second place to look in
15 repos, and a fallback path would be needed during migration.

Revisit if a seam key fails to parse after 2026-12-01, or if a repo's extra-run
rules turn out to be expressible as fields and the judge's tokens are
measured high.

## Prior requests

- #2852 — "Add typed repo contract (.agent-repo.toml) replacing AGENTS.md Markdown scraping" (closed 2026-12-15, Chris)
