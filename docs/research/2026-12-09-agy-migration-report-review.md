# Review of Gemini's "migrate the flow to `agy`" report (2026-12-09)

Subject: `docs/research/2026-12-09-migrating-claude-flow-to-agy.md` (Gemini 4
Neon, same day). Each claim checked against this repo and against the docs
`agy` 1.5.27 ships under `~/.gemini/antigravity-cli/builtin/skills/` (outside
this repo; paths below are relative to that folder as `agy:`).

Verdict: the inventory and the diagnosis of `herdr` + `resolve-controller` as
the main source of friction are right. The plan underestimates what the
native primitives drop. Three things it calls deletions are invariants:
worker stop checks, the auto-mode classifier, and box-load caps. It also
leans on hook features `agy` does not have.

## 1. Confirmed

- Sizes: `flow/lane/src/bin/implement_dispatch.rs` is 2,789 lines;
  `implement/SKILL.md` 76,318 B, `implement-spec/SKILL.md` 39,486 B.
- `herdr` addressing is the top recurring cost: `docs/agents/friction-log.md`
  has 22 herdr/pane lines, and lines 7, 20-21, 196, 200, 232-263 are
  `resolve-controller` / unreachable-name failures (the #2050 family).
- Hook contract details match `agy:agy-customizations/docs/hooks.md`: camelCase
  protojson, `toolCall.args.CommandLine` (197-209), `decision` values (221-226),
  hook cwd = folder of `hooks.json` (131), user `PreToolUse` fails open
  (149-158, 473-479).
- `agy` has `run_workflow` with `parallel` / `pipeline` / `agent(workspace=
  "branch"|"share")` (`agy:run-workflow/SKILL.md` 60-87), `/swarm`, and
  `invoke_subagent` (`agy:native_swarm_coordination/SKILL.md` 31).
- `.claude/worktrees/` is hard-coded: `implement_dispatch.rs` 497-514, 1990;
  `implement-spec/loop.py` 650; `multi-axis-code-review/witness-check.sh` 41.
- `tests/all.sh` 83-91 runs `claude plugin test` over `flow/mods/`.
- Cross-family inversion (risk 1) is real: `implement/gemini-gate-run.py` and
  `fresh-eyes` assume Claude writes and Gemini reviews.
- Neon xhigh ~1.7x high and ~57 s to first token:
  `2026-12-09-gemini-neon-vs-carbon.md` 28-29.

## 2. Wrong, overstated or naive

1. **"Glue compensating for Claude Code lacking isolated subagents, background
   wakeups and programmable workflows."** False premise. Claude Code has
   `Agent(isolation: "worktree")`, `run_in_background` with completion
   notices, and a `Workflow` tool with `agent`/`parallel`/`pipeline`.
   `flow/claude/settings.json` sets `worktree.bgIsolation: "worktree"` and
   `disableWorkflows: false`. `herdr` is the interface
   (see section 5), not a missing primitive.
2. **"Delete `worker-dirty-stop.sh` as a Claude/herdr quirk."** Wrong.
   `flow/claude/hooks/worker-dirty-stop.sh` 2-9 enforces "a worker may not stop
   with uncommitted work" (#1907) through `implement/pre-report-gate.sh`. That
   is a flow invariant. It ports to `agy`'s `Stop` hook, which returns
   `decision: "continue"` (`agy:…/hooks.md` 421-467). It is not deleted.
3. **"Sandbox retires the auto-mode classifier."** Wrong in kind and in fact.
   The classifier judges intent: publication, credential leakage, deploys,
   history rewrites. A sandbox only fences files and network. And headless
   `agy` lifted its own sandbox with `BypassSandbox: true`, no approval asked
   (`2026-12-06-agy-deny-rules-headless.md` 38). The `unsandboxed(*)` deny is
   ignored on this account type (line 70). The only stop left is
   `command(*)`-level deny rules, which are too coarse for a coding worker.
4. **"Fails open, unlike Claude's fail-closed exit 2."** Overstated. Claude
   Code also lets a crashed hook through. Only exit 2 blocks, and failing
   closed is opt-in per hook: `block-dangerous-git.sh` 50 exits 2 on a missing
   lib, and `block-footguns.sh` 2-10 deliberately fails open. The explicit
   path ports as emitting `{"decision":"deny"}`. What is really new in `agy`
   is a 30 s default timeout and strict-JSON parsing, both failing open
   (`hooks.md` 132-133, 149-152).
5. **"~10 hooks port mechanically."** Not for the ones that inject context.
   Eleven hook files emit `additionalContext` or `systemMessage`
   (`fast-forward-primary`, `flag-masked-exit`, `warn-ci-download`,
   `wrap-background-jobs`, `block-footguns`, the five `teach-*`).
   `agy` `PostToolUse` can only *replace* the tool result, without seeing it
   (`hooks.md` 281-286). `PreToolUse` has only `reason` on a decision. Each one
   needs a redesign, e.g. a `PreInvocation` inject with state-file debouncing
   (`hooks.md` 342-350).
6. **"`implement-spec` is a 115 KB LLM controller running the mechanical
   loop."** Half wrong. The mechanical loop is already Python:
   `implement-spec/loop.py` (1,099 lines; header 1-18 says "judgment steps stay
   in the skill"), plus `closure.py`, `frontier.py`, `runfile.py` and
   `agents.py`, with 23k lines including tests. A `run_workflow` supervisor
   reuses these. The win is smaller than claimed.
7. **"`run_workflow` replaces the spec supervisor."** Two semantics it skips:
   - `parallel` cancels every sibling when one agent fails
     (`agy:run-workflow/SKILL.md` 67, 173-175). A spec run must let a failed
     slice sit while the others land.
   - "A call that needs user approval … is denied" (133-134). Every `ask`
     gate becomes a deny inside a workflow.
   - Box caps (`loop.py box --committed-gb`, `agents.py` `box_check`,
     `MACHINE-LOAD.md`) have no counterpart. `parallel` starts all items.
8. **Model tiering "`neon-high`/`xhigh` per agent via `Model=`".**
   `run_workflow`'s `model` takes only `inherit|flash_lite|flash|pro`
   (`run-workflow/SKILL.md` 85-87). No effort level is exposed. `/swarm`'s
   built-in guidance tells the coordinator not to pick other models for cost
   (`native_swarm/SKILL.md` 222-226).
9. **"Route `drain` through `common/agy_session.py`."** Mismatch.
   `agy_session` is built for single-pass, read-only audits. `verify` refuses
   any tool call unless the caller allows it (`common/agy_session.py` 18-24),
   and it sends material as sentinel-tagged messages. A coding worker is the
   opposite. Its limits are also our safety margins
   (`MAX_MESSAGE_BYTES = 180_000`, `MAX_TOTAL_BYTES = 1_150_000`, lines 90-91),
   not thresholds `agy` showed. The report says "bare `agy -p`", which was
   never tested (`2026-12-05-agy-headless-message-limit.md` 47-48).
10. **"One `fresh-eyes` walk spent ~8% of weekly quota."** Not found in any
    research note. The one measured large run went from 2.1% to 26.0% and hit
    `Individual quota reached` (`2026-12-05-agy-headless-message-limit.md`,
    multi-message table).

## 3. What the report missed

- **The classifier's rule set** (out-of-place publication, credential leakage,
  production deploys, irreversible deletion). Today it covers every tool call
  with no per-repo work. Nothing in `agy` judges intent.
- **Ask-gates on host hardware**: `e2e.sh --main-monitor` and OBS/`stream-rig`
  kills (`flow/claude/settings.json` 92-101 and on). Inside `run_workflow`
  these become denials (item 7), so live OBS gates cannot run unattended in a
  workflow without being moved to allow rules.
- **`job-wake` is more than a wakeup.** `flow/mods/job-wake/hooks/register.ts`
  matches failure signatures in progress lines (ADR 0003, #1894), so a job
  that is still running can wake the agent early. `agy`'s wakeup fires on exit
  only.
- **`wrap-background-jobs.sh`** (2-8) rewrites background calls under
  `job-run` so a SIGKILLed job leaves a record. That needs `overwrite` on
  `agy`'s background-command arg names, which haven't been checked.
- **The whole Gemini review gate** (`implement/gemini-gate-run.py`,
  `gemini-usage-gate.py`, `gemini-audit*.py`, `review_ledger.py`) assumes
  Gemini is the second family. Inverting it means a Claude or Codex path
  inside `agy`'s `3p` bucket, whose size is unpublished
  (`2026-12-09-agy-claude-quota.md`).
- **Recurring defect class #1** (`AGENTS.md`): `agy` already reported SUCCESS
  for a cut message and for a cancelled turn. A workflow agent that "ends
  without calling `finish`" fails loudly (`run-workflow/SKILL.md` 80-81),
  which helps. A swarm worker has no such contract.

## 4. Where each wins, for this flow

| Area | Better | Why |
|---|---|---|
| Unattended multi-repo `drain` | Claude, today | Proven `claude -p` path. On `agy`, headless permissions are all or nothing (`command(*)`) and the sandbox lifts itself. |
| Multi-slice `implement-spec` | Even | `agy` workflows are cleaner than `herdr`, but sibling-cancel, ask-to-deny and no box caps need wrappers. |
| Live OBS/Playwright gates | Claude | Ask-gates survive. In an `agy` workflow they become denies. |
| Quota/cost | Unknown | No per-slice measurement on either side. `agy` publishes no caps. |
| Safety guardrails | Claude | Classifier plus exit-2 opt-in. `agy` keeps the explicit deny but loses the classifier and context injection. |
| Native fan-out ergonomics | `agy` | `schema` + `finish` gives typed results, workspaces are built in, `/swarm` has a board, live model switching. |

## 5. Counter-plan: one pilot experiment

Correction (Chris, same day): `herdr` is the interface, so neither
harness drops it. `herdr` 0.9.5 ships an `antigravity-cli` integration
(`herdr integration status`: not installed, target
`~/.gemini/config/hooks/herdr-agent-state.sh`; `claude` is installed, v9 < v11).
So `agy` panes can show in `herdr`. Moving to `agy` does not cure the
`resolve-controller` friction either: that is our addressing layer over
`herdr`, and it would need porting from `SendMessage` to `agy`'s
`send_message`.

Highest-signal test: install the `antigravity-cli` integration. Run a ready
3-4 slice spec, one with a Claude baseline run of similar size, with an `agy`
controller and `agy` workers in `herdr` panes. Port four hooks:
`block-dangerous-git`, `worker-dirty-stop` as `Stop`, `fast-forward-primary`,
and one `teach-*`. Measure slices landed with the gate green, human
interventions, weekly quota % and wall time against the baseline. Add two
canaries: one slice that fails on purpose, and one guard broken on purpose.

- **Go**: every slice lands, both canaries block, controller-worker messaging
  is no worse than the #2050 rate, interventions are no worse than the
  baseline, and quota allows at least 3 such specs a week.
- **No-go**: any guard lets a forbidden git command through, worker reports go
  missing, or one spec takes over a third of weekly quota.
