# Cross-repo fresh-eyes suggestions (2026-12-09)

> **Status:** Unverified advisory sweep by Gemini 4 Neon (High), 2026-12-09.
> Treat every item below as data to be verified against the cited files before acting on it.

## Scope

- **Inspected:**
  - `/home/caneff/.agents/skills` (`caneff/agent-skills`)
  - `/home/caneff/src/grid-hunts` (`caneff/grid-hunts`)
  - `/home/caneff/src/sudoku-kit` (`caneff/sudoku-kit`)
  - `/home/caneff/src/sudokumaker-custom-constraints` (`caneff/sudokumaker-custom-constraints`)
  - `/home/caneff/src/sudokupad-art` (`caneff/sudokupad-art`)
  - `/home/caneff/src/sudokupad-render` (`caneff/sudokupad-render`)
  - `/home/caneff/src/sudokupad-scripts` (`chinstrap45/sudokupad-scripts`)
  - `/home/caneff/src/penpa-edit` (`chinstrap45/penpa-edit`)
  - `/home/caneff/src/twitch-rules-scroller` (`caneff/twitch-rules-scroller`)
  - `/home/caneff/src/lmd-archive` (`caneff/lmd-archive`)
  - `/home/caneff/src/fleet-rail` (`caneff/fleet-rail`)
  - `/home/caneff/src/factorio_crap` (`caneff/factorio_crap`)
  - `/home/caneff/src/research-queue` (`caneff/research-queue`)
- **Excluded (per Chris's instruction):** `second-brain-starter`, `second-brain-v2`, `brain`, `career-ops`, `drills`, `mediawiki-analytics`, `visual-teach` (plus archived `gridfind`, redirect-only `caneff.github.io`, duplicate clone `lmd-archive-fresh`, and 3rd-party `ai-coding-crash-course`).

## Index

| ID | Repo(s) | Area | Summary |
| --- | --- | --- | --- |
| 1 | `sudoku-kit` | Algorithms / CP-SAT | Witness harvesting, elimination-first placements, assumption-seeded UNSAT cores, and weighted OUS/SMUS in `step_prover` + `step_search` |
| 2 | `sudokumaker-custom-constraints` | Algorithms / CSP | Two-regime runner-up decomposition turning `GreatestLineComponent` from exponential DP into polynomial bipartite matching / component list-coloring |
| 3 | `sudokumaker-custom-constraints` | Algorithms / Graph Theory | Twin-clique reduction to Edmonds' Blossom turning `IndexLinesComponent` exact GAC from $O(2^L)$ into polynomial $O(L^3)$ |
| 4 | `grid-hunts` | SAT / CEGAR / Correctness | Residual `--all`/`--resume` symmetry bug in `zero_hunt.py` + algebraic stabilizer subgroups, shortest Benders cuts, minimal UNSAT cores, static lex-leader breaking, and selector-clause leak |
| 5 | `grid-hunts` | CP-SAT Modeling | Replace $10^8$ base-10 linear sums in `doppelganger_rank/model.py` with Boolean lex-less chains; pin root & drop flow symmetry in `counting_shaded/shapes.py` |
| 6 | `agent-skills` | Architecture / Control Plane | Replace 115 KB of LLM-interpreted orchestration prose (`implement`, `implement-spec`) with a deterministic state-machine supervisor |
| 7 | `agent-skills` | Scheduling / Throughput | Replace widest-closure-first + coarse directory holds in `loop.py`/`closure.py` with critical-path DAG scheduling, optimistic parallelism, and `runfile`-aware `frontier.py` |
| 8 | `agent-skills` + fleet | Testing / Reliability | `.agent-seam.toml` manifest (stop regex-parsing `AGENTS.md`), executed-file completeness checks for `--test-force-exit`, and `perf stat` / cgroup-isolated budgets |
| 9 | `sudoku-kit`, `sudokupad-render`, `sudokupad-art`, `sudokupad-scripts`, `sudokumaker-custom-constraints` | Cross-Repo Unification | Deduplicate drifting SudokuPad codecs, decode `fpuzzles`/compact-`scl` in pure Python for HAR-free CI, and share one live-DOM contract canary |
| 10 | `sudokupad-scripts`, `penpa-edit` | Fuzzing / Verification | Upgrade post-hoc V8 coverage to coverage-guided corpus mutation, warm-page pooling, explicit Undo/Redo/Save state-machine oracles, and unify both fuzz engines |
| 11 | `sudokupad-scripts` | Userscript Architecture | Script load-order permutation fuzzing + esbuild single-file bundling replacing `// <lib:name>` copy-blocks and PR-conflicting `@version` churn |
| 12 | `penpa-edit` | Fork Maintenance / Engine Split | AST method-level upstream diff triage for `class_p.js` + bidirectional link-serialization equivalence oracle |
| 13 | `sudokupad-art`, `lmd-archive`, `sudokupad-render` | Visual QA / Graphics | Direct SVG-DOM geometric linting pre-rasterization + OKLab $\Delta E$ diff heatmaps in `render_compare.py` |
| 14 | `twitch-rules-scroller` | Stream Rig / Windows / OBS | Move 347-line `PZPR_RULES` out of 366 KB global `*://*/*` userscript onto `server.mjs`; replace DOM popover + `SetSystemCursor` + `RestoreWatcher`s with OBS cursor overlay + `WaitForSingleObject` supervisor; break up 318-file flat root |
| 15 | `fleet-rail` | Desktop Automation | Rewire obsolete `orca-ide` hooks to `herdr` + `~/.cache/spec-run/` and replace Electron with a lightweight C# layered window |
| 16 | `factorio_crap` | Modding / Factorio 2.0 | Sync missing Factorio 2.0 recipe properties (`allow_quality`, `surface_conditions`, `maximum_productivity`, `factoriopedia_alternative`, late-mutated `ingredients`) |
| 17 | `research-queue` | Workflow Hygiene | Stop committing empty weekly `drain 0 job(s)` runs, or fold into `agent-skills/fresh-eyes` |

---

## A. Algorithmic & Combinatorial Optimization Breakthroughs

### 1. `sudoku-kit`: Witness harvesting, elimination-first search, assumption-seeded cores, and weighted OUS

- **Files:**
  - `/home/caneff/src/sudoku-kit/src/sudoku_kit/step_prover.py` (lines 291–372)
  - `/home/caneff/src/sudoku-kit/src/sudoku_kit/step_search.py` (lines 241–350)
- **What is happening now:**
  1. `step_search.py:242` (`_prove`) checks `self._verdict(prove, claim, named).status == "proved"` and discards `witness` on every refuted claim. (By contrast, `_unsupported()` at `step_prover.py:360` *does* harvest `supported[c].add(s.Value(x[c]))`, so the pattern is already known in the file, just missing from the outer search that runs 100x more solves.)
  2. `_claims()` (`step_search.py:311-318`) yields all $k$ placements `Place(cell, (d,))` (each running $k-1$ negated CP-SAT solves inside `prove`) *and* all $k$ single-digit eliminations `Place(cell, digits - {d})`.
  3. `irreducible()` (`step_prover.py:307-326`) performs linear greedy deletion over `self.named`, rebuilding `CpModel()` from scratch $|N|$ times.
  4. Greedy deletion finds an arbitrary BFS-ring-ordered MUS rather than the human-simplest deduction (directly tied to `spec-127`'s mechanical solve guide rejection, logged in `/home/caneff/.agents/skills/docs/agents/friction-log.md` line 224).
  5. `prove()` (`step_prover.py:300`) re-solves `ANY_GRID` from scratch on every proved claim to distinguish `"proved"` from `"contradictory"`.
- **Suggestions:**
  1. **Harvest refuted witnesses across rings:** When a solve over ring $R$ returns a witness grid $W$, every `(c, W[c])` is immediately proved satisfiable under $R$ and under every subset $R' \subseteq R$. Mark those `(cell, digit)` pairs supported before running further probes on $R$.
  2. **Elimination-first placement detection:** Test each single-digit elimination `x[cell] == d` at most once (skipping already-supported digits). Any cell where $k-1$ digits are infeasible immediately yields the placement without running $k(k-1)$ redundant placement sub-solves.
  3. **CP-SAT assumption-seeded UNSAT cores:** Enforce each named constraint with a Boolean assumption literal (`OnlyEnforceIf(a_i)` / reified constraint activation + `m.AddAssumptions(a)` + `s.SufficientAssumptionsForInfeasibility()`). One UNSAT solve shrinks a 40-constraint ring to a ~3–5 constraint core before greedy/QuickXplain minimization.
  4. **Weighted Optimal Unsatisfiable Subsets (OUS / MaxHS):** Assign cognitive cost weights per constraint family (e.g., house = 1, Kropki = 1, killer cage = 2, skyscraper = 3) and solve minimum-weight hitting-set OUS to find the globally easiest human step rather than an arbitrary greedy MUS.
  5. **Hoist `ANY_GRID`:** Check satisfiability of `(candidates, named, given)` once per state/ring instead of inside every proved `prove()` call.

### 2. `sudokumaker-custom-constraints`: Polynomial runner-up decomposition for `GreatestLineComponent`

- **File:** `/home/caneff/src/sudokumaker-custom-constraints/examples/greatest-line/GreatestLineComponent.js` (lines 28–200)
- **What is happening now:** `enumerateSupport` performs exponential backtracking in line order with string-concatenated memo keys (`stateKey`) carrying `(k, top, barredAt...)`, capped at `ENUMERATE_MAX_CELLS = [[9, 13], [16, 8], [20, 6], [25, 5], [Infinity, 4]]`. The comment notes the worst case is *"every cell open, the line inside one house."*
- **Mathematical reduction:** Fix the greatest cell $g$ and its value $v$. The rule $v > x_{\max} + x_{\text{2nd-max}}$ splits into two stateless regimes with no `top` state variable:
  - **Regime A ($x_{\max} \le \lfloor (v-1)/2 \rfloor$):** Every other cell $c \neq g$ independently restricts to $\text{cand}[c] \cap [1, \lfloor (v-1)/2 \rfloor]$.
  - **Regime B ($x_{\max} > \lfloor (v-1)/2 \rfloor$):** At most one other cell $h \neq g$ can take value $m \in (\lfloor (v-1)/2 \rfloor, v)$. Fixing $(h, m)$, every remaining cell $c \notin \{g, h\}$ independently restricts to $\text{cand}[c] \cap [1, v - 1 - m]$ (and $\neq m$ if $c$ sees $h$).
- **Consequence:**
  - On the exact worst case (line inside one house, arbitrary digit range and length), all cells form a clique, so both regimes reduce to **AllDifferent GAC (bipartite matching)** over $O(L \cdot D)$ subproblems — **polynomial time**, eliminating the 5-cell cap for large digit ranges.
  - On general lines, the problem splits independently across connected components of the `sees` graph, with domain sizes capped at $\lfloor (v-1)/2 \rfloor$ (at most 4 on 1–9).

### 3. `sudokumaker-custom-constraints`: Polynomial $O(L^3)$ exact GAC for `IndexLinesComponent`

- **File:** `/home/caneff/src/sudokumaker-custom-constraints/examples/index-lines/IndexLinesComponent.js` (lines 36–82)
- **What is happening now:** `involutionSupport` uses bitmask DP over $2^L$ assigned-position subsets, capping exact GAC at `EXACT_MAX_CELLS = 16` (64 KB memo, doubling per cell past 12) and falling back to weak `pairSupport` past 16. It also allocates `new Array(n)`, `line.map(...)`, and a fresh closure per `update`.
- **Graph-theoretic reduction:** An involution $f(f(i)) = i$ on $1..L$ is a 1-factor (perfect matching with self-loops) on graph $G = (V, E)$ where undirected edge $\{i, j\}$ exists iff $j \in \text{cand}[i] \land i \in \text{cand}[j]$ and self-loop $(i, i)$ exists iff $i \in \text{cand}[i]$.
  - Let $S = \{i \in V : i \in \text{cand}[i]\}$.
  - Form simple graph $G'$ by adding a twin vertex $i'$ for each $i \in S$ with edge $\{i, i'\}$, connecting all $S' = \{i' : i \in S\}$ into a clique, and adding one dummy vertex $w$ connected to all $S'$ iff $|S| \not\equiv L \pmod 2$.
  - **Bijection:** Every perfect matching $M'$ of $G'$ corresponds to a valid involution of $G$ (each $i \in V$ matches either $j \in V$ for a 2-cycle or $i'$ for a fixed point; the unmatched twins in $S' \cup \{w\}$ always have even cardinality and pair arbitrarily inside the clique).
- **Consequence:** Existence is $O(L^3)$ via Edmonds' Blossom algorithm, and full exact GAC (every edge/self-loop in at least one valid involution) runs in $O(L^3)$ via alternating-path reachability + matching-edge harvesting (marking all $L$ edges of each found matching supported at once). Exact GAC scales to arbitrary grid sizes (up to 29x29) with zero exponential blowup.

### 4. `grid-hunts`: Residual symmetry bug + 4 SAT-CEGAR speedups in `zero_hunt.py`

- **File:** `/home/caneff/src/grid-hunts/docs/research/2026-12-05-ubahn-parity-mirror/zero_hunt.py` (lines 324–432, 520–575)
- **Residual correctness bug still present after `ba86285`:**
  - `ba86285` fixed `cut_core(..., found=False)` for `--turn-free-rows` and `--min-cols` by restricting `maps` to the 4 row-preserving symmetries, forcing the withdrawal of 13 exact hunts (`d6b62f0`).
  - However, `cut_core(..., found=True)` (used by `--all` at line 570 and `--resume` at line 529) bypasses the `if not found` guard (`zero_hunt.py:399`) and still applies **all 8 $D_4$ maps**. Under asymmetric master constraints (`--double-style`, `--row-turns`, `--max-col-turns`, `--turn-free-rows`, `--min-cols`), if a found puzzle $P$'s transpose $P^T$ fails the master filter, barring supersets of $P^T$ can discard a superset $Q \supset P^T$ that is minimal among filtered puzzles.
- **Structural fix & 4 solver speedups:**
  1. **Algebraic stabilizer subgroups:** Have each CLI condition declare its stabilizer subgroup $H_i \le D_4$, compute $H = \bigcap_i H_i$ automatically for all symmetry cuts, and verify invariance on $n=4,5$ with a property test.
  2. **Minimum-nonzero counterexamples (shortest Benders cuts):** A cut $\bigvee_{p \in \text{nz}(M)} \text{pick}_p$ prunes $2^{-|\text{nz}(M)|}$ of the master search space. Claude hand-seeded `rectangle_loops` because they have few nonzeros, then accepted arbitrary dense CaDiCaL models from `second()`. Setting CaDiCaL phase preference toward `at[p][1] = False` (or running a fast greedy/MaxSAT minimization pass on $M$) systematically discovers the sparsest colliding network, yielding much shorter cuts on every round.
  3. **UNSAT core minimization in `build()`:** `m.solver.get_core()` (`zero_hunt.py:386`) returns a non-minimal core; one cheap deletion pass shrinks cores from ~8–10 literals to ~3–4, creating exponentially stronger blocking clauses.
  4. **Static lex-leader symmetry breaking on `master` + fixing the `self.check` selector leak:** Add static lex-leader clauses on `pick` for $\bigcap H_i$ (4x–8x pruning up front), and stop permanently leaking dead `sel` variables + 84-literal clauses into `self.check` on every round (`zero_hunt.py:424-430`).

### 5. `grid-hunts`: Fix two CP-SAT modeling pathologies (`doppelganger_rank` & `counting_shaded`)

- **Files:**
  - `/home/caneff/src/grid-hunts/finders/doppelganger_rank/model.py` (lines 97–103)
  - `/home/caneff/src/grid-hunts/finders/counting_shaded/shapes.py` (lines 73–98)
- **Suggestions:**
  1. **`doppelganger_rank/model.py`:** `self.numbers` encodes 9-cell lines as `sum(x[cell] * 10**(n-1-i))`. Linear constraints with coefficients spanning $1..10^8$ degrade CP-SAT's LP relaxation and bound propagation (and break base-10 uniqueness at $n \ge 10$ since $x \in [0, n]$). Replace with a **prefix-short-circuiting Boolean lex-less chain** (`lt_0 ∨ (eq_0 ∧ lt_1) ∨ ...`) so CP-SAT propagates directly in pure SAT clauses (two lines almost always diverge within digits 0–2).
  2. **`counting_shaded/shapes.py`:** `add_flow_connectivity` introduces 81 unpinned `root` booleans + 288 integer flow variables (`0..cap`) + 81 supplies, multiplying every connected shape by huge root and cycle-flow symmetries. Pinning `root` canonically to the **minimum-index shaded cell** (`root[i] <=> g[i] ∧ ¬⋁_{j<i} g[j]`) and replacing integer flow with **layered BFS depth variables** (or lazy cut-set connectivity callbacks) removes flow symmetry and shrinks the model ~4x.

---

## B. `agent-skills` — Breaking Out of the Prose-Orchestration Trap

### 6. `agent-skills`: Invert the control plane from 115 KB of LLM prose to a deterministic state-machine supervisor

- **Files:**
  - `/home/caneff/.agents/skills/implement/SKILL.md` (76 KB)
  - `/home/caneff/.agents/skills/implement-spec/SKILL.md` (39 KB)
  - `/home/caneff/.agents/skills/docs/agents/friction-log.md` (296 entries)
  - `/home/caneff/.agents/skills/docs/adr/0005-freeze-the-machinery-and-ablate.md`
- **Diagnosis:** The 296-entry friction log is overwhelmingly populated by an LLM executing mechanical distributed-systems choreography by hand: piping seam commands through `tail` (hiding exit 1), forgetting `runfile.py job --done`, sending to raw herdr names instead of `resolve-controller`, mistyping merge SHAs, hitting Skill-call `$1`/`$2` substitution bugs on embedded shell blocks (7+ occurrences), running `cp -a` on linked worktrees, and fighting `gh` REST pagination/502 glitches. Each incident added more prose or another guard script, lengthening the instructions and increasing drift.
- **Suggestion:** Invert the control plane. Put every deterministic state transition (branch/worktree creation, slot/core/memory accounting, seam selection and raw exit-code capture, PR merge polling, cross-spec wakeups, runfile transitions) inside a **single deterministic Python/Rust supervisor daemon**. Invoke LLM sessions strictly as stateless workers at judgment states (plan, implement, review, resolve semantic conflict). This eliminates >70% of recurring `friction-log.md` failure classes structurally.

### 7. `agent-skills`: Critical-path DAG scheduling, optimistic parallelism, and `runfile`-aware `frontier.py`

- **Evidence:** `/home/caneff/.agents/skills/docs/agents/friction-log.md` lines 37, 70, 95, 104, 106, 121, 240, 259, 282–284
- **What is happening now:**
  - `loop.py dispatch` picks **widest closure first**, maximizing how many sibling slices get blocked and ignoring blocked-by chain depth (e.g., line 240: a leaf delayed a 3-slice serial chain).
  - Coarse directory/generated-file holds (`tests/`, `docs/`, `examples/_shared/`, generated `docs/solve.html`) repeatedly force 5-slot runs to execute 1 slice at a time for hours, despite Chris's standing rule (*"never hold work back to avoid a rebase or a small conflict"*, line 283).
  - `frontier.py` reads GitHub issue open/closed state without consulting the active spec's `runfile`, so landed-on-`spec-<n>` slices stay marked as blocking downstream slices until the integration PR closes them (lines 36, 40, 55, 282).
- **Suggestions:**
  1. Schedule by **critical-path depth** in the blocked-by DAG, tie-breaking by *smallest* blocking degree.
  2. Replace directory/generated-file static holds with optimistic file-level dispatch + automatic rebase-and-retest on merge.
  3. Make `frontier.py` union GitHub state with the active spec's `runfile` landed set so landed slices unblock dependents immediately.

### 8. `agent-skills` + fleet: `.agent-seam.toml`, executed-file completeness checks, and deterministic budgets

- **Files:**
  - `/home/caneff/.agents/skills/tests/all.sh` (lines 1–140)
  - `/home/caneff/.agents/skills/docs/agents/friction-log.md` (lines 50, 53, 58–62, 204, 207, 230, 233–239, 243, 261–264, 287, 290–291)
- **Suggestions:**
  1. **Machine-readable seam config:** Replace regex-parsing Markdown `## End-to-end seam` prose bullets in `AGENTS.md` (which broke `closing_ticket.py` and `selector_check.py` across 5 repos) with a tiny `.agent-seam.toml` manifest per repo.
  2. **Test-completeness assertion:** Compare discovered test files against executed/reported test files in `node --test` wrappers so `--test-force-exit` silently dropping an entire suite while exiting 0 (line 291 — Defect Class #1) fails loudly.
  3. **Deterministic performance & memory isolation:** Replace load-sensitive wall-clock / CPU-second gates with `perf stat` instruction counts (load-invariant) and isolate heavy test/hunt workloads with `systemd-run --user --scope -p CPUQuota=... -p MemoryHigh=...` so concurrent `grid-hunts` runs cannot OOM-kill test workers (line 287).

---

## C. Cross-Repo Sudoku & Penpa Ecosystem

### 9. Unify drifting SudokuPad codecs, decode pure-Python formats for HAR-free CI, and share one live-DOM canary

- **Files:**
  - `/home/caneff/src/sudokupad-render/src/sudokupad_render/codec.py` (lines 1–120)
  - `/home/caneff/src/sudoku-kit/src/sudoku_kit/sudokupad_codec.py` (lines 1–120)
  - `/home/caneff/src/sudokupad-art/codec.py` (lines 1–25)
  - `/home/caneff/.agents/skills/docs/agents/friction-log.md` (lines 202, 253)
- **What is happening now:** `sudokupad-render` and `sudoku-kit` hold two forked copies of the exact same SudokuPad decoder + `sudokupad_loader.js`, already drifting (`sudoku-kit` has a 15 s fetch timeout, structured HTTP errors, and multi-prefix `.txt`/`.scl` support; `sudokupad-render` lacks all three). `sudoku-kit` CI breaks because `~/.cache/sudokupad-art/sudokupad.har` is machine-local, and `sudokumaker-custom-constraints` silently ran on a month-old HAR (`v2026.10.05` vs `v2026.11.08`).
- **Suggestions:**
  1. Single source of truth: extract one tiny `sudokupad-codec` package imported by both `sudokupad-render` and `sudoku-kit`.
  2. Pure-Python decode for `fpuzzles`/`fpuz` and compact `scl` so `sudoku-kit` tests run 100% offline on CI without HAR or Node.
  3. One shared daily **live-DOM/API contract canary** across `sudokupad-scripts`, `sudokupad-render`, and `sudokumaker-custom-constraints` to detect upstream app drift the day it ships.

### 10. `sudokupad-scripts` & `penpa-edit`: Coverage-guided + model-based fuzzing and shared fuzz engine

- **Files:**
  - `/home/caneff/src/sudokupad-scripts/live/fuzz/engine.mjs`
  - `/home/caneff/src/sudokupad-scripts/live/fuzz/coverage.mjs`
  - `/home/caneff/src/penpa-edit/live/ui-fuzz/engine.mjs`
- **What is happening now:** `sudokupad-scripts` collects V8 coverage via `page.coverage.stopJSCoverage()` (`coverage.mjs`) but only prints a post-hoc `neverRunReport` while `fast-check` runs blind random walks on cold pages. `penpa-edit/live/ui-fuzz/engine.mjs` is a copy-pasted sibling missing `blameLate`, coverage, and mutant/plant evaluation.
- **Suggestions:**
  1. **Coverage-guided corpus mutation:** Save action prefixes that discover new V8 code edges or new `{tool, mode, undoDepth, noteCount}` state fingerprints and mutate/extend from them to hit deep multi-step interactions quickly.
  2. **Explicit finite-state reference model (oracle):** Recent real fuzz catches (`#1601`, `#1611`, `#1612`, `#1615`, `#796`, `#798`) are almost all Undo/Redo/Restart/Reload state-invariant bugs. Comparing live page state against a small pure-JS reference model catches silent state corruption, not just crashes.
  3. **Warm page pool & unified engine:** Reuse a small pool of pre-booted Playwright pages (resetting `localStorage`/URL) for 3x–5x throughput, and share one fuzz engine across both repos.

### 11. `sudokupad-scripts`: Load-order permutation fuzzing & esbuild single-file bundling

- **Files:**
  - `/home/caneff/src/sudokupad-scripts/docs/sudokupad-changes.md`
  - `/home/caneff/src/sudokupad-scripts/docs/adr/0002-shared-code-copied-into-marked-blocks.md`
  - `/home/caneff/src/sudokupad-scripts/docs/adr/0010-text-anywhere-notes-follow-undo-through-undo-marks.md`
- **Suggestions:**
  1. **Load-order permutation matrix:** Multiple scripts wrap the same SudokuPad internals (`app.act`, `undoStack`, `renderPen`, `keydown`), yet live/fuzz tests inject scripts in one fixed order while real Tampermonkey users load them in arbitrary orders. Permuting injection order across `{color-by-digit, pen-tool-extras, text-anywhere, auto-rules-resizer}` catches wrapper-stacking bugs invisible today.
  2. **esbuild single-file output + release-time `@version` bumps:** Keep ADR 0002's single-file root `*.user.js` with zero `@require`, while replacing `// <lib:name>` marker copy-pasting (`sync-lib.js`) with real ES modules, tree-shaking (shrinking 333 KB `text-anywhere.user.js`), and zero PR merge conflicts from per-PR `@version` bumps.

### 12. `penpa-edit`: AST method-level upstream diff triage + bidirectional serialization oracle

- **Files:**
  - `/home/caneff/src/penpa-edit/adr/0001-split-engine-from-ui.md`
  - `/home/caneff/src/penpa-edit/docs/js/tool_calls.js`
- **Suggestions:**
  1. **AST method-level upstream triage:** As `docs/js/class_p.js` becomes `merge=ours`, have `upstream-merge.yml` diff upstream commits by JS method name (`acorn`), auto-dismissing changes to retired legacy UI methods and ticketing only engine/serialization/checker changes.
  2. **Bidirectional serialization equivalence oracle:** Fuzz identical edit/undo/redo/import/export sequences against upstream `index.html` and the new Engine API and assert byte-identical Penpa link output, proving ADR 0001's link-compatibility invariant on every split slice.

### 13. `sudokupad-art` & `lmd-archive`: Pre-raster SVG DOM linting + OKLab $\Delta E$ diff heatmaps

- **Files:**
  - `/home/caneff/src/sudokupad-art/render_compare.py`
  - `/home/caneff/src/sudokupad-art/lmd_archive.py`
  - `/home/caneff/src/sudokupad-art/oklch.py`
- **Suggestions:**
  1. **SVG DOM geometric assertions in `sudokupad-render`:** Capture canonicalized SVG before PNG rasterization so automated tests can assert geometric invariants (art lines overlapping givens/clues, clipping outside `viewBox`, OKLCH contrast against cell fills) in milliseconds with zero antialiasing noise.
  2. **OKLab $\Delta E$ heatmap row in `render_compare.py`:** Reuse `oklch.py` to add a perceptual difference heatmap row between `BASE` and each variant, immediately surfacing subtle 1 px shifts or color drift invisible at 800 px contact-sheet scale.

---

## D. Streaming Rig & Desktop Automation

### 14. `twitch-rules-scroller`: Trim 366 KB global userscript, replace dual-cursor hacks with OBS overlay + `WaitForSingleObject` supervisor, and unflatten the 318-file root

- **Files:**
  - `/home/caneff/src/twitch-rules-scroller/sudokupad-sync.user.js` (lines 1–480)
  - `/home/caneff/src/twitch-rules-scroller/stream-rig.cs` (lines 85–136)
  - `/home/caneff/src/twitch-rules-scroller/StreamCursor.cs`
  - `/home/caneff/src/twitch-rules-scroller/board-crop.mjs`
- **Suggestions:**
  1. **Move `PZPR_RULES` off `*://*/*` onto `server.mjs`:** `sudokupad-sync.user.js` runs on `@match *://*/*` (every Chrome tab on every site) and inlines 347 lines of English `PZPR_RULES` plus base64 cursor bitmaps (366 KB total), even though `server.mjs` (`127.0.0.1:4777`) is the sole consumer. Send only the 10-byte genre slug from the page and split the cursor helper from the puzzle-sync script.
  2. **Single OBS cursor overlay + `WaitForSingleObject` supervisor:** Pushing `GetCursorPos` + `GetCursorInfo` shape at 60 Hz from `stream-rig.exe` to a single OBS BrowserSource overlay eliminates both per-page `<canvas popover="manual">` injection (which fights Bitwarden popovers `#1673`, shadow roots, and strict CSPs) and global Win32 `SetSystemCursor` mutations + detached `WmiPrvSE` `RestoreWatcher` processes. Replacing the 500 ms `obs64` polling loop + WMI query with a single supervisor waiting via **`WaitForSingleObject` on the `obs64` process handle** gives instant 0 ms cleanup of Litra key light, HDR, Night Light, and `server.mjs`.
  3. **Group the 318-file flat root into domain folders (`rig/`, `obs/`, `server/`, `e2e/`, `userscript/`):** Breaks up the flat import graph that serialized 40-slice specs in `friction-log.md` line 37.

### 15. `fleet-rail`: Rewire obsolete `orca-ide` hooks to `herdr`/`spec-run` and replace Electron with C#

- **Files:**
  - `/home/caneff/src/fleet-rail/DECISION.md` (lines 62–78)
  - `/home/caneff/src/fleet-rail/hooks/beat.sh`
- **Suggestions:**
  1. `beat.sh` still reads `orca-ide worktree list --json`, though Orca was removed in September 2026. Rewiring it to read `herdr` + `~/.cache/spec-run/*.json` + `job-run` status lets the 5-minute beat surface multi-repo spec runs waiting on Chris's rulings.
  2. Replace the Electron shell (`app/`) with a small native C# Win32/WPF always-on-top layered window using the same zero-dependency pattern proven in `twitch-rules-scroller/stream-rig.cs` (~10 MB RAM vs ~150 MB).

---

## E. Smaller Repos

### 16. `factorio_crap`: Factorio 2.0 prototype-property parity in `textplates-huge`

- **File:** `/home/caneff/src/factorio_crap/mods/textplates-huge/data-final-fixes.lua` (lines 31–78)
- **Suggestion:** Copies `category`, `hidden`, `enabled`, `allow_productivity`, `order`, `subgroup`, and `localised_name` from `large_recipe`, but skips `allow_quality`, `surface_conditions`, `maximum_productivity`, `factoriopedia_alternative`, and any late `ingredients` mutations from Nullius/overhaul mods. Add a declarative property-parity test against real Nullius + Space Age prototype dumps.

### 17. `research-queue`: Stop empty weekly commits or fold into `agent-skills/fresh-eyes`

- **Files:**
  - `/home/caneff/src/research-queue/drain.ts`
  - `/home/caneff/src/research-queue/docs/adr/0001-no-deep-research-pro-harness.md`
- **Suggestion:** Skip committing when `drained === 0` (the last 11 commits are empty `drain 0 job(s)` commits), or retire the standalone TypeScript drainer and fold queued research jobs into `agent-skills/fresh-eyes`, which already manages quota-gated Gemini Neon `--walk` runs into `docs/research/`.
