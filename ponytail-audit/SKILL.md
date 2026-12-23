---
name: ponytail-audit
description: >
  Whole-repo audit for over-engineering: scans the entire codebase for a
  ranked list of what to delete, simplify, or replace with stdlib/native
  equivalents. Use when the user says "audit this
  codebase", "audit for over-engineering", "what can I delete from this repo",
  "find bloat", "ponytail-audit", or "/ponytail-audit". One-shot report, does
  not apply fixes.
---

Over-engineering audit, repo-wide. Scan the whole tree — scope
defaults per `~/.agents/skills/all-audits/SKILL.md`'s Scope section. Rank
findings biggest cut first. Skip vendored, generated, and dependency trees
(`node_modules`, `dist`, `.venv`, `vendor`, build output, lockfiles) and any
`.git/` or `worktrees/` tree — audit only the project's own tracked source.

## Tags

- `delete:` dead code, unused flexibility, speculative feature. Replacement: nothing.
- `stdlib:` hand-rolled thing the standard library ships. Name the function.
- `native:` dependency or code doing what the platform already does. Name the feature.
- `yagni:` abstraction with one implementation, config nobody sets, layer with one caller.
- `shrink:` same logic, fewer lines. Show the shorter form.
- `bloat:` a function or class ruff's `PLR` rules flag as oversized —
  too many branches (`PLR0912`), arguments (`PLR0913`), statements
  (`PLR0915`), or public methods (`PLR0904`). Replacement: split it along
  its actual seams.

## Hunt

Deps the stdlib or platform already ships, single-implementation interfaces,
factories with one product, wrappers that only delegate, files exporting one
thing, dead flags and config, hand-rolled stdlib, long-method/large-class
bloaters.

Verify before you list — grep the symbol across the tree and confirm zero real
callers, so a finding survives a skeptic. A file's own test does not count as a
caller; any other test does, because another feature's test that runs or
imports the file keeps it alive. A dead export whose only caller is its own test
still counts; say so.

Every finding card carries three checks, each shown on the card:

1. **A `path:line` in a function body for each claim of what code does.** A
   name or a docstring is never the evidence.
2. **Every edit the cut forces**, including any test other than the file's own,
   listed with its `path:line`.
3. **A GitHub issue search for rulings that keep the code** (`gh issue list
   --search "<symbol or file>" --state all`). Name the issue that rules, or say
   the search found none.

**Mechanical lead for `bloat:`.** With the pinned ruff
(`~/.agents/skills/all-audits/SKILL.md` § Pinned tools), run
`~/.agents/skills/.venv/bin/ruff check --select PLR0912,PLR0913,PLR0915,PLR0904 --output-format json <scope>`
first — a candidate list, not a verdict, the mechanical-scan role `audit.py`
plays for `test-audit`. Read each hit same as any other tag: a large
function whose branches are one honest dispatch, not tangled special-casing,
is a `Deliberately leaving alone`. Card it the usual way — tag `bloat:`, the
rule code named in the one-sentence problem, files, before/after.

## Present the audit as an HTML report

Deliver the audit as an **HTML report** (a page plus the `assets/` folder
`copy_assets` writes beside it), the same way
`/improve-codebase-architecture` and `/thermo-nuclear-code-quality-review` do —
not as a wall of terminal one-liners.

Write the report to `<report-dir>/report.html`; its body follows
`~/.agents/skills/ponytail-audit/HTML-REPORT.md`. Deliver it per
`~/.agents/skills/all-audits/harness/HTML-REPORT.md` — making the folder,
copying the assets beside it, opening it, and handing off the absolute path
all live there.

The report is styled with the **visual-teach** design system — vendored `vt-*`
components and `--vt-*` theme tokens, the same system the teaching lessons and
the two sibling review skills use. It loads **no external host**: CSS, JS, Prism
grammars, and Mermaid all come from local files copied beside the report, so it
opens offline and carries a working light/dark mode. Show each cut as a
**before/after** — the code as it stands beside the one-line replacement (or
`— gone —` for a straight delete). Reach for a `vt-mermaid` graph only when the
cut is a shape — a one-implementation seam collapsing into its sole caller, a
wrapper chain flattening — not for every card.

The report leads with a one-line **verdict**, then a **top cut** headline card
for the single biggest reduction, then the ranked finding cards (each with a tag
badge, a line-count chip, the files, the one-sentence problem, the before/after,
and win bullets), and closes with a **Deliberately leaving alone** list so the
reader sees what was considered and consciously kept — the real abstractions and
the deliberate redundancy, each with the reason it stays
(`~/.agents/skills/all-audits/harness/AUDIT-RUN.md` § Whether it should exist).

Rank **biggest cut first.** The header shows the total,
`net: -<N> lines, -<M> deps possible`, counting only cuts whose card passed all
three checks in **Hunt**; each card carries its own line count. Nothing to cut: a one-card report whose verdict is `Lean already.
Ship.`

See `~/.agents/skills/ponytail-audit/HTML-REPORT.md` for the card anatomy and
the tag→badge palette, and
`~/.agents/skills/all-audits/harness/HTML-REPORT.md` for the shared scaffold
and the `copy_assets` asset step.

## Write the findings in plain language

The HTML is a deliverable a reader judges — write every finding in plain,
present-tense sentences a maintainer understands on the first read. The tags
(`delete:`/`stdlib:`/…) and the steering metaphors ("bloat", "dead
flexibility") are for you; the card prose says what is actually true and what it
costs. "This class is never constructed outside its own test" beats "speculative
YAGNI cruft". State the replacement concretely — the stdlib function by name,
the one-line form, or "nothing".

## Boundaries

Complexity only. Correctness bugs, security holes, and performance go to a
normal review pass, not this one. A single smoke test or `assert`-based
self-check is the minimum, not bloat — never flag it for deletion.
Lists findings, applies nothing. One-shot.
