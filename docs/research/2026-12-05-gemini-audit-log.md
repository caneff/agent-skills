# Gemini audit log (#2248)

The weekly audit of the pull requests that skipped the Gemini pass
(`implement/gemini-audit.md`) keeps two things here: where each repo's next
audit starts, and what each audit found.

**Audit marks.** One line per audited repo, `- <repo>: <YYYY-MM-DD> <sha>`,
the date of that repo's last audit and the full sha of the newest merge it
covered on the default branch. `<repo>` is the review cache's directory name.
`implement/gemini-audit.py run` reads the line;
`implement/gemini-audit.py mark --sha <sha>` writes it, once that audit's
findings are filed, and is its only writer. A repo with no line has never
been audited, and `run` refuses until one is written. The `skills` line
starts the first Gemini audit at this spec's landing (#2241): its sha is the
newest PR merge on `origin/main` when the spec's review was fixed (#2258).

- skills: 2026-12-05 7c11a5717d15afc8d71fc59cba6c7dfe8f2d5307

2026-12-05: the PRs merged in `skills` between 2026-10-03 (the retired
engine's last audit mark, `9761cb22`) and this spec's landing whose pass was
skipped under the retired engine were not audited, and no Gemini audit will
read them. Their skip rows are in the ledger archive `review_ledger.py
migrate` wrote.

One row per audit that ran.

| Audit | PRs | confirmed | also found by Claude | disputed | confirmed findings |
|---|---|---|---|---|---|
