# Migrating the Claude-specific dev flow to Gemini / Antigravity CLI (`agy`) (2026-12-09)

> **Status:** Advisory migration assessment by Gemini 4 Neon (High), 2026-12-09.
> Grounded in `/home/caneff/.agents/skills/flow/`, `implement/`, `implement-spec/`, `drain/`, `multi-axis-code-review/`, `common/agy_session.py`, and the built-in `agy-customizations` / `antigravity-guide` docs. Verify each claim against live files before acting on it.

## Executive Summary

Leaving Claude Code for Gemini via Antigravity CLI (`agy`) splits cleanly into three tiers:

1. **Works nearly as-is (~65% of total investment):** All repo `AGENTS.md`, `CODING_STANDARDS.md`, `GLOSSARY.md`, ADRs, single-agent skills, git hooks, `gh` tracker tooling, `tests/all.sh`, and project test/fuzz suites.
2. **Mechanical port (~1–2 days):** Global rules (`CLAUDE.md` → `~/.gemini/config/`), `settings.json` permissions/sandbox, ~10 safety/workflow shell hooks ported to `hooks.json` (camelCase protojson), and retiring 2 of 3 Claude TypeScript mods (`job-wake` is native in `agy`).
3. **Orchestration rewrite — mostly deletion (~1–2 weeks):** `flow/lane/` (Rust `implement-dispatch`, `resolve-controller`, `herdr.rs`, `sessions.rs`), `herdr` panes, `SendMessage`, and 115 KB of LLM-interpreted orchestration prose (`implement/SKILL.md` + `implement-spec/SKILL.md`) are replaced by `agy`'s native primitives (`invoke_subagent` with isolated workspaces, `run_workflow` in Python, `/swarm`, `schedule`, and `common/agy_session.py` / Conversations API).

**Recommended strategy:** Do not lift-and-shift `herdr` + `flow/lane/` onto `agy`. Instead, pilot solo interactive work + one `run_workflow` migration (`multi-axis-code-review`), measure real weekly quota burn, and then replace `implement-spec` / `drain` with native Python workflows.

---

## 1. Coupling Inventory

Scan of `/home/caneff/.agents/skills` (excluding `.git`, `.venv`, `node_modules`, `target`, and `docs/research`, 3,923 files total, including `.claude/` and `.scratch/`):

| Coupling surface | Files matching | Where the live coupling lives |
| --- | --- | --- |
| `.claude/` paths & worktrees | 409 | `flow/`, `implement-spec/`, `multi-axis-code-review/`, `drain/`, `implement/`, per-repo `.claude/hooks/` |
| `herdr` pane orchestration | 309 | `flow/lane/src/herdr.rs`, `implement_dispatch.rs`, `resolve_controller.rs`, `flow/bin/herdr-*`, `drain/` |
| `SendMessage` / `Agent` / `TaskCreate` | 302 | `flow/claude/hooks/worker-send-*`, `implement/`, `implement-spec/`, `multi-axis-code-review/` |
| Claude hooks / `settings.json` / auto-mode | 435 | `flow/claude/settings.json`, `flow/claude/hooks/*`, `flow/mods/*`, `flow/bin/automode-entry` |
| `claude -p` / `claude plugin` CLI calls | 90 | `drain/drain.py`, `all-audits/`, `tests/all.sh` (`claude plugin test`), `flow/` |

The core takeaway: **nearly all hard Claude coupling is concentrated in `flow/` + the four orchestration skills (`implement`, `implement-spec`, `drain`, `multi-axis-code-review`).** The other ~80 skills and all target repos' engineering code are mostly portable.

---

## 2. Layer-by-Layer Migration Matrix

### Layer A — Keep As-Is (~0 effort)

| Component | Why it already works |
| --- | --- |
| Per-repo `AGENTS.md`, `CODING_STANDARDS.md`, `GLOSSARY.md`, `docs/adr/`, `.audit-ignore.md` | `agy` natively walks up from CWD to the repo root loading `AGENTS.md` and `GEMINI.md` hierarchically. |
| `.agents/skills/*/SKILL.md` (single-agent skills) | `agy` natively discovers `.agents/skills/*/SKILL.md` with progressive disclosure. Only occasional prose tool names (`Bash` → `run_command`, `AskUserQuestion` → `ask_question`) need cleanup. |
| Git hooks (`flow/lane/hooks/commit-identity-guard*.sh`, `sudokupad-scripts/hooks/pre-push-main-gate.sh`) | Invoked by `git`, completely independent of the agent harness. |
| Standalone CLIs & gates (`tests/all.sh`, `suite-edges.py`, `job-run`, `issue-counts`, `repo-hygiene`, `runfile.py`, `closure.py`, `frontier.py`, `closing_ticket.py`, `selector_check.py`, `review_ledger.py`, `fix_check.py`) | Pure Python/Bash/Rust tools over git and `gh`. |
| Usage monitoring (`flow/ccstatusline-table/helpers/gemini-usage.py`, `flow/systemd/gemini-usage-refresh.timer`) | Already built and running for Gemini. |

### Layer B — Mechanical Port (~1–2 days)

#### Global instructions & output style
- Mount [flow/claude/CLAUDE.md](file:///home/caneff/.agents/skills/flow/claude/CLAUDE.md) and its companion docs (`SHELL-SAFETY.md`, `MACHINE-LOAD.md`, `OPERATIONS.md`, `QUOTA.md`, `REPOS.md`, `RESEARCH-FIRST.md`, `SYMPTOMS.md`, `VISUAL-INSPECTION.md`, `WORKFLOW.md`) plus [flow/claude/output-styles/quill.md](file:///home/caneff/.agents/skills/flow/claude/output-styles/quill.md) under `~/.gemini/config/` (or `.agents/rules/*.md` with `always_on` / `model_decision` triggers).
- Remove Claude-specific env vars (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`, `CLAUDE_CODE_PLUGIN_DIRS`, `ANTHROPIC_CUSTOM_MODEL_OPTION*`, `CLAUDE_PTY_*`). Keep `BASH_ENV` (`wsl-interop-repoint.sh`) in shell startup (`~/.bashrc`).

#### Permissions & sandbox ([flow/claude/settings.json](file:///home/caneff/.agents/skills/flow/claude/settings.json) → `~/.gemini/antigravity-cli/settings.json`)
- **What simplifies:** `agy` runs commands inside a secure **terminal sandbox** by default (`BypassSandbox: false`), auto-approving workspace reads/writes/builds/tests without an LLM auto-mode classifier. This retires `defaultMode: "auto"`, [flow/bin/automode-entry](file:///home/caneff/.agents/skills/flow/bin/automode-entry), and most of the 60-line `permissions.allow` list.
- **What must be ported explicitly:**
  - `ask` / `deny` guards for host-impacting commands: `e2e.sh *--main-monitor*`, `taskkill*obs64*`, `taskkill*stream-rig*`, `Stop-Process*obs*`, `Stop-Process*stream-rig*`.
  - MCP server allow/deny rules (`mcp__exa__*`, `mcp__c4ai__*` → `~/.gemini/config/mcp_config.json`).
  - Off-by-default skill list (`skillOverrides` → `skills.json` / plugin config).

#### Shell hooks ([flow/claude/hooks/](file:///home/caneff/.agents/skills/flow/claude/hooks) → `hooks.json`)

| Disposition | Hooks |
| --- | --- |
| **Port (~10 hooks)** | `block-dangerous-git.sh`, `block-footguns.sh` (+ `.py`), `flag-masked-exit.sh`, `wrap-background-jobs.sh`, `refresh-landed.sh`, `fast-forward-primary.sh`, `warn-ci-download.sh`, `teach-filing.sh`, `teach-merge.sh`, `teach-process-kill.sh`, `teach-visual.sh` (plus `command-scan-lib.sh`, `teach-lib.sh`) |
| **Delete (~11 hooks)** | `worker-send-refuse.sh`, `worker-send-alert.sh`, `worker-stop-alert.sh`, `worker-dirty-stop.sh`, `worker-alert-lib.sh`, `herdr-agent-state.sh`, `controller-restore` (all exist to patch Claude + `herdr` quirks) |
| **Port per-repo** | Repo-local `.claude/hooks/*` (e.g., `penpa-edit/.claude/hooks/deny-recording-writes.mjs`) → `.agents/hooks.json` in each repo |

**Exact contract differences when porting each hook:**
1. **Matchers:** `Bash` → `run_command`, `Edit|Write|MultiEdit` → `edit_file|write_file`, `SendMessage` → `send_message`.
2. **Input schema (camelCase protojson):**
   - Claude stdin: `{ "tool_name": "Bash", "tool_input": { "command": "..." }, "cwd": "..." }`
   - `agy` stdin: `{ "toolCall": { "id": "...", "name": "run_command", "args": { "CommandLine": "..." } }, "cwd": "...", "conversationId": "...", "hookEventName": "PreToolUse" }`
3. **Output schema (strict camelCase protojson):**
   - `PreToolUse` stdout: `{ "decision": "allow" | "deny" | "ask" | "force_ask", "reason": "...", "overwrite": { ... } }`
   - `PostToolUse` stdout: `{}` or `{ "overwriteResult": "..." }`
   - `SessionStart` stdout: `{ "injectSteps": [{ "systemMessage": { "systemMessage": "..." } }] }`
4. **Working directory note:** `agy` executes hook commands with process CWD set to the directory containing `hooks.json`; the agent's workspace path is in stdin's `cwd` / `workspacePaths` fields.

#### Claude Code TypeScript mods ([flow/mods/](file:///home/caneff/.agents/skills/flow/mods))
- **`job-wake`:** **Delete.** `agy`'s `run_command` backgrounding + reactive wakeup wakes the agent automatically when a background task finishes.
- **`tmp-redirect`:** Replace with a small `PreToolUse` hook using `overwrite` (or rely on the sandbox).
- **`agent-model`:** Replace with `invoke_subagent(..., Model=...)` (or a `PreToolUse` hook matching `invoke_subagent`).
- Remove `claude plugin test` discovery from [tests/all.sh](file:///home/caneff/.agents/skills/tests/all.sh#L83-L91) once `flow/mods/` is retired.

---

### Layer C — Multi-Agent Orchestration (The Real Rewrite)

Today's orchestration stack has **~5,000+ lines of glue** whose entire purpose is compensating for Claude Code lacking native isolated-workspace subagents, native reactive background wakeups, and programmable multi-agent workflows:

- [flow/lane/src/bin/implement_dispatch.rs](file:///home/caneff/.agents/skills/flow/lane/src/bin/implement_dispatch.rs) (2,789 lines) + `resolve_controller.rs`, `controller_adopt.rs`, `controller_restore.rs`, `herdr.rs`, `sessions.rs`
- [implement/SKILL.md](file:///home/caneff/.agents/skills/implement/SKILL.md) (76 KB)
- [implement-spec/SKILL.md](file:///home/caneff/.agents/skills/implement-spec/SKILL.md) (39 KB)
- [drain/SKILL.md](file:///home/caneff/.agents/skills/drain/SKILL.md) + `drain/drain.py`
- `multi-axis-code-review/SKILL.md`

#### Why NOT lift-and-shift `herdr` + `flow/lane/` onto `agy`
Porting `implement_dispatch.rs` to spawn `agy` inside `herdr` panes preserves every failure mode documented in [friction-log.md](file:///home/caneff/.agents/skills/docs/agents/friction-log.md) (pane-name drift, `resolve-controller` failures, PID/session-file scraping, prompt-injection stalls) while adding `agy` headless CLI quirks on top.

#### Recommended mapping onto `agy` native primitives

| Current Claude mechanism | Native `agy` replacement | What gets deleted |
| --- | --- | --- |
| `implement-dispatch` + `herdr` + `.claude/worktrees/` + `SendMessage` | `invoke_subagent(TypeName, Role, Prompt, Workspace="share"\|"branch", Model=...)` + reactive `send_message(Recipient=conversationId)` | `herdr.rs`, `sessions.rs`, `resolve-controller`, `controller-adopt`, `controller-restore`, `worker-send-*` hooks, `~/.claude/sessions/*.json` scraping |
| `multi-axis-code-review` (3 parallel `Agent` axes + Codex/Gemini gate) | `run_workflow` Python script using `parallel(...)` over Standards / Spec / Correctness agents + structured aggregation | Manual capture shell blocks, Skill `$1` arg-substitution bugs, hand-merged review sidecars |
| `implement-spec` (115 KB LLM controller managing slots, closures, merges, fix rounds) | `run_workflow` Python supervisor calling `closure.py` / `frontier.py` / `gh` directly in Python and invoking fresh `agent(...)` workers only for planning, coding, reviewing, and conflict resolution | LLM-driven mechanical loop, forgotten `runfile.py job --done`, pipe-masked exit codes, `fanout-brief.py` two-worker refusal workarounds |
| Interactive multi-worker fleet | `/swarm` with `workspace: "share"` and live `model` switching | Manual `herdr` pane juggling |
| `Monitor` / `tail -F` progress waits / `job-wake` | Native reactive wakeup + `schedule` (one-shot timers with `TimerCondition` / recurring crons) | `Monitor` awk pipelines, `flow/mods/job-wake` |
| Unattended `drain` & nightly backstop (`claude -p`) | Python supervisor using [common/agy_session.py](file:///home/caneff/.agents/skills/common/agy_session.py) (or the Antigravity Python SDK / local `conversations` HTTP+JSON API) | `claude -p` chooser and headless build invocations |

---

## 3. Five Real Risks & Gotchas to Verify Before Switching

1. **Cross-family code review inverts:** Currently Claude writes code and Gemini Neon reviews it (`gemini-gate-run.py` / `fresh-eyes`). If Gemini writes code, invert the adversarial axis — route the second-family review pass to Claude (via `agy`'s `3p-weekly` / `3p-5h` Claude Opus/Sonnet bucket noted in [2026-12-09-agy-claude-quota.md](file:///home/caneff/.agents/skills/docs/research/2026-12-09-agy-claude-quota.md)) or Codex so you keep genuine cross-family diversity.
2. **Quota burn & latency on multi-worker specs:** Per [2026-12-09-gemini-neon-vs-carbon.md](file:///home/caneff/.agents/skills/docs/research/2026-12-09-gemini-neon-vs-carbon.md) and [2026-12-09-agy-claude-quota.md](file:///home/caneff/.agents/skills/docs/research/2026-12-09-agy-claude-quota.md), Google publishes no numerical quota cap, Neon `xhigh` is ~1.7x the cost of `high` with ~57 s time-to-first-token, and one large `fresh-eyes` walk spent ~8% of weekly quota. A 5-slot `implement-spec` + `drain` cadence will require explicit model tiering (`flash` / `high` for routine slices, `neon-high` / `xhigh` for specs and reviews — supported natively via `invoke_subagent(Model=...)`).
3. **User `PreToolUse` hooks fail open in `agy`:** Per `agy-customizations/docs/hooks.md`, malformed stdout from a user/workspace `PreToolUse` hook logs an error and **allows** execution (unlike Claude Code's fail-closed exit code 2). Backstop critical safety boundaries (`block-dangerous-git`, OBS/monitor guards, recording-write bans) with:
   - strict unit tests on every hook's JSON output,
   - native `agy` permission `deny`/`ask` rules in `settings.json`, and
   - git `pre-push` / `pre-commit` hooks (which always fail closed).
4. **Headless `agy` limits:** Bare `agy -p` silently truncates messages past ~180 KB, compacts past ~1.15 MB, exits 0 on print timeout, and spawns browser login windows if logged out. Keep routing all headless automation (`drain`, nightly backstop) through [common/agy_session.py](file:///home/caneff/.agents/skills/common/agy_session.py) (which already guards all four) or through the Antigravity Python SDK / `conversations` HTTP API.
5. **Hardcoded `.claude/worktrees/` assumptions:** Update scripts and repo hooks that detect worker checkouts via `.claude/worktrees/` (e.g., `merge-cleanup`, `penpa-edit` hooks, `witness-check.sh` `node_modules` linking, `.gitignore` rules) to detect generic linked worktrees / `agy` branched workspaces via `git rev-parse --git-dir` vs `--git-common-dir`.

---

## 4. Recommended Phased Migration Plan

| Phase | Duration | Scope | Exit Criterion |
| --- | --- | --- | --- |
| **Phase 1: Solo interactive parity** | 1–2 days | Symlink global rules + `quill.md` to `~/.gemini/config/`; translate `settings.json` guards; port the ~10 keepable hooks to `hooks.json` with strict JSON tests. | Comfortable doing normal interactive coding, `/triage`, `/grilling`, `/to-spec`, `/to-tickets`, and `/diagnosing-bugs` in `agy`. |
| **Phase 2: Workflow pilot & quota measurement** | 2–3 days | Rewrite `multi-axis-code-review` as a `run_workflow` Python script (with a 3p Claude or Codex adversarial pass) and run 2–3 real PR reviews + 1 small spec via `invoke_subagent(Workspace="share")`. | Measured weekly quota % per slice and per review; confirmed acceptable latency and model tiering (`flash` vs `high` vs `xhigh`). |
| **Phase 3: Replace `implement-spec` & `flow/lane/`** | ~1 week | Build a thin Python `run_workflow` spec supervisor backed by existing `closure.py`, `frontier.py`, `runfile.py`, and `selector_check.py`; retire `herdr` + `implement-dispatch` for `agy` runs. | Full multi-slice spec lands cleanly end-to-end without `herdr`. |
| **Phase 4: Unattended `drain` & cleanup** | 2–3 days | Point `drain/drain.py` chooser/worker runs at `agy_session.py` / Conversations API; port per-repo `.claude/hooks/`; archive `flow/mods/` and obsolete `herdr` hooks. | Unattended `drain` runs green across at least two target repos. |
