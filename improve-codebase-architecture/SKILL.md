---
name: improve-codebase-architecture
description: Scan a codebase for deepening opportunities, present them as a visual HTML report, then grill through whichever one you pick.
disable-model-invocation: true
---

# Improve Codebase Architecture

Surface architectural friction and propose **deepening opportunities** — refactors that turn shallow modules into deep ones. The aim is testability and AI-navigability.

This command is _informed_ by the project's domain model and built on a shared design vocabulary:

- Call the Skill tool with "codebase-design" for the architecture vocabulary (**module**, **interface**, **depth**, **seam**, **adapter**, **leverage**, **locality**) and its principles (the deletion test, "the interface is the test surface", "one adapter = hypothetical seam, two = real"). Use these terms exactly in every suggestion, and don't drift into "component," "service," "API," or "boundary."
- The domain language in `GLOSSARY.md` gives names to good seams; ADRs in `docs/adr/` record decisions this command re-opens only on new evidence (`~/.agents/skills/all-audits/harness/IGNORE-FILE.md` § New evidence).

## Process

### 1. Explore

**Scope before you scan — YAGNI.** Deepening a module pays off by making future changes to it easier, so put extra weight on the parts of the codebase that have recently changed. Decide *where* to look before you look:

- If the user named a direction — a module, a subsystem, a pain point — take it, and skip the inference below.
- Otherwise, walk back a good stretch of the commit history (`git log --oneline`) to find the codebase's hot spots — the files and areas that keep coming up — and let those paths pull your attention first. If the changes are scattered with no clear hot spot, widen the net.

Whatever you scope to, skip vendored, generated, and dependency trees (`node_modules`, `dist`, `.venv`, `vendor`, build output, lockfiles) and any `.git/` or `worktrees/` tree — deepen only the project's own tracked source.

Read the project's domain glossary (`GLOSSARY.md`) and any ADRs in the area you're touching first.

Then walk the codebase — through a sub-agent with a fresh context window when the scoped area is big enough that the raw reads would crowd your context. Don't follow rigid heuristics — explore organically and note where you experience friction:

- Where does understanding one concept require bouncing between many small modules?
- Where are modules **shallow** — interface nearly as complex as the implementation?
- Where have pure functions been extracted just for testability, but the real bugs hide in how they're called (no **locality**)?
- Where do tightly-coupled modules leak across their seams?
- Which parts of the codebase are untested, or hard to test through their current interface?

Apply the **deletion test** to anything you suspect is shallow: would deleting it concentrate complexity, or just move it? A "yes, concentrates" is the signal you want.

**Mechanical signals.** Alongside the organic walk, run two tool passes over
the scoped area and let confirmed hits pull attention the same way a hot spot
does — leads, not verdicts:

- **Complexity** —
  `~/.agents/skills/.venv/bin/radon cc --json --min C <scope>`. A block radon ranks
  C or worse is a shallowness signal: the interface hides branching the caller
  can't see, which is exactly what the deletion test should be run against.
- **Coupling / import cycles** —
  `~/.agents/skills/.venv/bin/lint-imports`. If the target repo
  already declares a config (`.importlinter`, or `[tool.importlinter]` in
  `pyproject.toml`), run it as-is. If it doesn't, make `<report-dir>` now
  (`~/.agents/skills/all-audits/harness/AUDIT-RUN.md`'s write-and-deliver
  step; the report below reuses it), write a minimal temp config there (root package
  = the top-level package directory, one broad `independence` contract over
  its immediate subpackages), run import-linter against that, then discard
  it. A reported cycle or forbidden import is a tightly-coupled-seam
  candidate for the leaking-across-seams question above.

Both feed the same candidate cards below — name the tool finding (a radon
rank, an import-linter cycle) in the card's **Problem**, the same way an organically
spotted seam would be; no separate report.

### 2. Present candidates as an HTML report

Write an HTML file to `<report-dir>/report.html`, in the run's one report folder, beside its copied assets. Making the folder, opening the report and handing off its path follow the harness HTML-REPORT.md.

The report is styled with the **visual-teach** design system — the same vendored `vt-*` components and `--vt-*` theme tokens the teaching lessons use — so it opens offline, carries a working light/dark mode, and loads no external host. At render time, copy the assets the report uses next to it with `pagelib.copy_assets` (see the harness HTML-REPORT.md) and link them relatively. Use **Mermaid** (vendored, via the `mermaid.js` bridge) for graph-shaped structure — call graphs, dependencies, sequences — and hand-built `vt-diagram` divs/SVG for the editorial visuals (mass diagrams, cross-sections). Each candidate gets a **before/after visualisation**. Be visual — the diagrams carry the weight.

For each candidate, render a card with:

- **Files** — which files/modules are involved
- **Problem** — why the current architecture is causing friction
- **Solution** — plain English description of what would change
- **Benefits** — explained in terms of locality and leverage, and how tests would improve
- **Before / After diagram** — side-by-side, custom-drawn, illustrating the shallowness and the deepening
- **Recommendation strength** — one of `Strong`, `Worth exploring`, `Speculative`, rendered as a badge

Open the report with a **Top recommendation** section, above the candidates, as `HTML-REPORT.md` lays out: which candidate you'd tackle first and why.

**Use GLOSSARY.md vocabulary for the domain, and the `/codebase-design` vocabulary for the architecture.** If `GLOSSARY.md` defines "Order," talk about "the Order intake module," not "the FooBarHandler," and not "the Order service."

**ADR conflicts**: a candidate that contradicts an existing ADR is surfaced only as `~/.agents/skills/all-audits/harness/IGNORE-FILE.md` § New evidence. Mark it clearly in the card (e.g. a warning callout: _"contradicts ADR-0007 (2026-01-15) — it did not weigh…"_). Don't list every theoretical refactor an ADR forbids.

See [HTML-REPORT.md](HTML-REPORT.md) for the full HTML scaffold, diagram patterns, and styling guidance.

Do NOT propose interfaces yet. After the file is written, ask the user: "Which of these would you like to explore?"

### 3. Grilling loop

Once the user picks a candidate, run the `/grilling` skill to walk the decision tree with them — constraints, dependencies, the shape of the deepened module, what sits behind the seam, what tests survive.

Side effects happen inline as decisions crystallize — run the `/domain-modeling` skill to keep the domain model current as you go:

- **Naming a deepened module after a concept not in `GLOSSARY.md`?** Add the term to `GLOSSARY.md`. Create the file lazily if it doesn't exist.
- **Sharpening a fuzzy term during the conversation?** Update `GLOSSARY.md` right there.
- **User rejects the candidate with a load-bearing reason?** Offer an ADR, framed as: _"Want me to record this as an ADR so future architecture reviews don't re-suggest it?"_ Only offer when the reason would actually be needed by a future explorer to avoid re-suggesting the same thing; skip ephemeral reasons ("not worth it right now") and self-evident ones.
- **Want to explore alternative interfaces for the deepened module?** Call the Skill tool with "codebase-design" and use its design-it-twice parallel sub-agent pattern.
