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
been audited, and `run` refuses until one is written. The `skills` line is
carried over from the audit this one replaces.

- skills: 2026-10-03 9761cb225583ca6adeabb990fc9c98c53858492f

One row per audit that ran.

| Audit | PRs | confirmed | also found by Claude | disputed | confirmed findings |
|---|---|---|---|---|---|
