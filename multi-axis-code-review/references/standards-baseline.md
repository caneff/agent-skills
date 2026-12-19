# Standards baseline: code smells and the over-engineering lens

On top of whatever the repo documents, the Standards axis always carries the **smell baseline** below — a fixed set of Fowler code smells (_Refactoring_, ch.3) that applies even when a repo documents nothing. Two rules bind it:

- **The repo overrides.** A documented repo standard always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation — and, like any standard here, skip anything tooling already enforces.

Each smell reads *what it is* → *how to fix*; match it against the diff:

- **Mysterious Name** — a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code** — the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy** — a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps** — the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession** — a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches** — the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery** — one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change** — one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality** — abstraction, parameters, or hooks added for needs the spec doesn't have. → delete it; inline back until a real need shows.
- **Message Chains** — long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man** — a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest** — a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.
- **Restating Comment** — a comment that says what the code already says. → delete it; keep only what the code cannot say.

**The over-engineering lens.** On top of the smells, the Standards axis runs an over-engineering review — the sharpest depth on "is this well-built?". It hunts what to **delete**, not what to rename. Five tags, one line each — location, what to cut, what replaces it:

- `delete:` dead code, unused flexibility, speculative feature. → replacement: nothing.
- `stdlib:` a hand-rolled thing the standard library ships. → name the function.
- `native:` a dependency or code doing what the platform already does. → name the feature.
- `yagni:` an abstraction with one implementation, config nobody sets, a layer with one caller. → inline it until a second caller exists.
- `shrink:` same logic, fewer lines. → show the shorter form.

This lens **owns** the three smells above that are really over-engineering — Speculative Generality, Middle Man, Refused Bequest. Report each such cut **once**, under the over-engineering subsection (SKILL.md step 4), never twice. A single smoke test or `assert`-based self-check is the minimum, not bloat — never flag it as a cut.

**Every cut gets a sidecar line too** (#1021). An over-engineering cut is a
finding like any other — it escapes disposition when it lives in prose only.
Assign each cut a stable id in its own series — `OE1`, `OE2`, … — cite that id
beside the cut in the prose subsection, and give it a line in the same
`findings-standards-<n>.jsonl` sidecar as the rest of the Standards axis's
findings ([`sidecar.md`](sidecar.md)), `axis` still `"standards"` and `severity` always
`"judgement"` — an over-engineering cut is not a documented repo standard, and
the **Always a judgement call** rule above already says nothing here can be
`hard`. The caller's disposition joins an `OE` id exactly as it joins an `S`,
`P`, or `C` one — nothing about the id format is axis-specific.

**The split lens.** When the diff splits a file, or adds a kept-whole entry to a size-exception list, the Standards axis also asks the following, in the terms of [`codebase-design/SKILL.md`](../../codebase-design/SKILL.md). It is a judgement call like the smells; evidence for each question is the five shapes in `docs/research/2026-12-14-ratchet-split-audit.md`.

For each new piece:

- **Few names against much hidden.** Are the names other files import from it few against what it hides? A piece whose interface is nearly as large as its body is shallow.
- **The deletion test.** Folded back into the original, would any complexity move? If none does, the piece was a pass-through.
- **A seam that varies.** Does the cut follow something that varies on its own (a second adapter, a retired pass, a language path, a mode entered by a literal command, a behaviour under test)? One adapter is a hypothetical seam.
- **Import-time state.** Did state set at import become an ordering rule between files (one must load first)? That is interface the split added.

For a kept-whole entry: the reason must name the seam that was tried and the names that would have crossed it. A reason that only says the file is cohesive or large fails the check.
