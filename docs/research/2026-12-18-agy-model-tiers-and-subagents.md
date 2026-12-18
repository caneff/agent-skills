# Antigravity (`agy`) model tiers and subagent `Model` mapping

Researched 2026-12-18 during the `#3003` grilling (agy worker backend). Combines
official Antigravity documentation and blogs (fetched 2026-12-18) with live
subagent transcript probes on this box (`agy` 1.5.32, Google AI Ultra).

## 1. Gemini 4 model hierarchy (official docs & blogs)

Sources: [Choose a model](https://antigravity.google/docs/models.md),
[Plans](https://antigravity.google/docs/plans.md),
[Gemini 4 Neon blog](https://antigravity.google/blog/gemini-4-neon-in-google-antigravity/) (2026-11-18),
[Gemini 4 Hydrogen & Orchestrator blog](https://antigravity.google/blog/gemini-4-hydrogen-in-google-antigravity/) (2026-11-12).

| Model | CLI identifiers (`agy models`) | Role & relative cost |
|---|---|---|
| **Gemini 4 Carbon** | `gemini-4-carbon-{low,medium,high}` | **Heaviest / most expensive** long-horizon reasoning model ($4.00 / $20.00 per 1M input/output tokens on Gemini API Standard, [AI Studio changelog](https://aistudio.google.com/docs/changelog) 2026-12-01; not a cheap tier). |
| **Gemini 4 Neon** | `gemini-4-neon-{low,medium,high,xhigh}` | Flagship daily coding & agent model (#1 on Artificial Analysis Coding Agent Index, 58.6; **32% lower cost per task than Carbon** at High). |
| **Orchestrator (Neon)** | `gemini-pro-orchestrator-neon` (`gemini-pro-orchestrator` uses Carbon) | Dynamic hybrid in one session: **Neon** plans and answers read-only reviews/questions directly; **Hydrogen** executes searches, edits, builds, and tests, handing back on friction. On Terminal-Bench 4.1, Orchestrator (Carbon+Hydrogen) reached near-Carbon success with **~24% less quota and ~19% faster** completion. |
| **Gemini 4 Hydrogen** | `gemini-4-hydrogen-{low,medium,high,xhigh}` | **Fast, cheap everyday coding/execution model** (GA 2026-11-12, $1.50 / $7.50 per 1M input/output tokens on Gemini API Standard; 51–54 on Intelligence Index, 57% on Terminal-Bench 4.1 — >3× Gemini 3.8 Flash's 18.2%). Available on all plans including Free; replaced Gemini 3.8 Flash. |

Active vs retired (checked 2026-12-18): **Gemini 4 Argon** and **Gemini 3.8 Flash**
were removed from Antigravity on 2026-11-30 ([9to5Google](https://9to5google.com/2026/12/01/google-antigravity-argon-flash/))
and `gemini-4-argon` was deprecated in AI Studio on 2026-12-15 (auto-routed to
`gemini-4-carbon`). **Gemini 4 Hydrogen** is active and not deprecated.

All Gemini models share the account's Gemini 5-hour and weekly quota buckets;
"Quota is consumed proportionally to the cost of the tokens" (`agy -p /usage`).

## 2. What `invoke_subagent` `Model` tiers actually resolve to (live probes)

Docs ([Custom subagents](https://antigravity.google/docs/subagents.md)): both
`invoke_subagent`'s `Model` parameter and custom agent `.md` frontmatter
`model:` accept only abstract tiers (`inherit`, `flash_lite`, `flash`, `pro`),
not raw CLI model slugs. `run_workflow` accepts the same four tiers.

Live probes on 2026-12-18 (parent session on `gemini-4-neon-xhigh`, invoking
`research` subagents and reading the `model` field of `PLANNER_RESPONSE` in
each subagent's `transcript.jsonl`):

| `invoke_subagent` `Model` | Observed `model` in `transcript.jsonl` | Real tier |
|---|---|---|
| `flash_lite` | `gemini-3.5-flash-lite` | Legacy tiny lookup model |
| `flash` | `gemini-4-hydrogen-tiered-high` | **Gemini 4 Hydrogen (High)** |
| `pro` | `gemini-4-hydrogen-tiered-xhigh` | **Gemini 4 Hydrogen (XHigh)** — *not* Neon or Carbon |
| `inherit` | `gemini-4-neon-xhigh` (matches parent) | **Parent's active model** |

## 3. Architectural consequences for `#3003`

1. **`pro` is not Neon.** Passing `Model: "pro"` to `invoke_subagent` runs
   `gemini-4-hydrogen-tiered-xhigh`, not Gemini 4 Neon. The only way an
   `invoke_subagent` worker or reviewer runs **Neon** (or **Orchestrator**) is
   `Model: "inherit"` under a parent running that model.
2. **A Hydrogen subagent cannot escalate its own child to Neon via `invoke_subagent`.**
   If a routine worker subagent runs on `flash` (`gemini-4-hydrogen-tiered-high`),
   its nested `diff-reviewer` subagents can at most run `pro`
   (`gemini-4-hydrogen-tiered-xhigh`), unless review runs outside `invoke_subagent`
   (e.g. headless `agy -p --model gemini-4-neon-high`) or the worker runs under
   `Orchestrator (Neon)` (not yet probed for `inherit` preservation).
3. **Carbon is not the cheap model.** For cheap `agy -p` headless helpers
   (drain's bundle chooser, extra-runs judge, visual judge), **Gemini 4 Hydrogen**
   (`gemini-4-hydrogen-high`) is the cheap fast tier, not Carbon.
4. **Workspace isolation probe (`Workspace: "share"`, 2026-12-18):**
   `invoke_subagent(..., Workspace="share")` creates an unlocked linked git
   worktree at
   `~/.gemini/antigravity-cli/worktrees/<parent-conv-id>/subagent-<Role>-<Type>-<hash>`
   registered in `git worktree list --porcelain` with a `subagent-*` initial
   branch; it stays on disk while the subagent is `idle` (resumable via
   `send_message`) and is removed along with its initial branch on
   `manage_subagents(kill)`.

## Not probed

- Whether `Model: "inherit"` inside a parent running `gemini-pro-orchestrator-neon`
  preserves Orchestrator hand-offs in the child subagent or flattens to a single
  model.
- Whether `agy -p --agent diff-reviewer --model gemini-4-neon-high` honours
  `flow/agy/agents/diff-reviewer.md`'s frontmatter and tool restrictions.
