# Build gates

**Gate mode.** `audit.py --gate [path]` and `audit.mjs --gate [path]` are the
build-gate form of pass one: they report **only** the assertion-free and
duplicate-name smells and skip anything under a `fixtures/` directory. Those
two gate because a test that has no assertion, or that a later definition of
the same name replaced, cannot fail at all — a machine can call that a defect
without reading anything. Every other smell still runs and still fails when
the behavior breaks, so blocking a merge on one costs more than it buys; they
stay report-only. That includes the uncollected-class case of lost test.

Three exit statuses: **0** clean, **1** hollow tests found, **2** unable to
check. Only gate mode ever returns 1 — a report never fails a build — but 0 and
2 mean the same thing in both modes. A path that does not exist gets 2, never 0
— a gate that reports success while it scanned nothing is a lie, and a typo in
a repo's wiring would otherwise make that repo's gate permanently green.
`audit.mjs` also exits 2 when `@babel/parser` is missing.

The `fixtures/` exemption matches a directory of that name at any depth, so the
gate prints how many findings it suppressed, per gated smell (`N assertion-free
finding(s) suppressed under fixtures/.`, `N duplicate-name finding(s) suppressed
under fixtures/.`) even when it passes — otherwise a repo could park hollow
tests under a directory it named `fixtures` and never notice.

**Prose gate.** `audit.py --prose-gate [path]` is a separate gate for the
prose-assertion smell alone (#1959): it fails, naming the file and the test, on
a test whose only assertions are containment checks on a prose file, including
one that reads the file through a helper of its own module that does nothing
else. Fixtures are skipped; `PROSE_BASELINE` in `audit.py` is empty
(#1963), fails when an entry goes stale, and gets no new entry. Exit 2,
never 0, when it crashes or reads no test file. In this repo
`test-audit/prose-gate.test.sh` runs it on every seam run, narrowed or not.

Wire it into a repo by adding it to the command that repo's `AGENTS.md`
`## End-to-end seam` section names. In this repo that is
`test-audit/assertion-free-gate.test.sh`,
picked up automatically by `tests/all.sh`'s `*.test.sh` discovery.

**The JS gate's remaining blind spot.** A file whose every test is
assertion-free has no assertion to be recognized by, so the runner *import* is
what identifies it — which leaves one case uncovered: a vitest file run
in globals mode, importing nothing, whose every test is assertion-free. It is
invisible to both signals. `audit.py` has no equivalent limit; it audits any
`test_*.py` outright.
