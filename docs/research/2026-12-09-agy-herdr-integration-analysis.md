# `agy` + `herdr` integration and worker topology trade-offs (2026-12-09)

> **Status:** Live-verified empirical check and topology analysis by Gemini 4 Neon (High), 2026-12-09.
> Follow-up to `docs/research/2026-12-09-migrating-claude-flow-to-agy.md` and Claude's review in `docs/research/2026-12-09-agy-migration-report-review.md`. Treat as data to verify before acting on it.

## 1. Live Empirical Findings (`herdr 0.9.5` + `agy 1.5.27`)

Verified live from inside a running `agy 1.5.27` session hosted in `herdr 0.9.5` pane `wD:pE` (`HERDR_ENV=1`, `TERM_PROGRAM=herdr`):

### What works out of the box
- **First-class agent kind:** `herdr agent start <name> --kind agy --pane <id> -- <agy-args...>` lists `agy` as a supported built-in kind.
- **Built-in hook integration:** `herdr integration status` ships `antigravity-cli` targeting `~/.gemini/config/hooks/herdr-agent-state.sh` (currently not installed on this box).
- **Live TUI detection works even without the hook:** `herdr agent explain wD:pE` returned `agent: agy`, `state: working`, matching `/home/caneff/.local/state/herdr/agent-detection/remote/agy.toml` (`version 2026.10.05.1`, rule `esc_cancel_footer_working`). The manifest covers `working` (`esc to cancel` / braille spinner), `blocked` (permission, question, trust prompts), and `idle` (`? for shortcuts`).
- **Cleaner session identity:** `herdr` exports `HERDR_ENV=1`, `HERDR_WORKSPACE_ID`, `HERDR_TAB_ID`, `HERDR_PANE_ID`, and `HERDR_SOCKET_PATH` into `agy`'s shells, and `agy` exports `ANTIGRAVITY_CONVERSATION_ID` directly — removing the need for `flow/lane/src/sessions.rs`'s ancestor-PID scraping of `~/.claude/sessions/<pid>.json`.

### Four concrete `herdr` + `agy` gotchas
1. **False-`idle` while background tasks or subagents are still running (by design):**
   - `herdr --skill` explicitly states: *"Antigravity and Grok can be idle while background tasks or subagents keep running, so a settled-state wait is not proof those jobs have finished."*
   - `/home/caneff/.local/state/herdr/agent-detection/remote/agy.toml` (lines 25–27) explicitly states: *"Background tasks and subagents show `· N task(s)` in the footer and a task panel under the prompt box. Once the agent is back at its prompt they do not count as working."*
   - **Impact:** `drain.py`'s `wait_for_worker`, `implement-dispatch`'s waits, and `merge-cleanup`'s `is_idle()` check will treat an `agy` pane waiting on background tests or subagents as finished unless they also consult `runfile.py` / `job-run`.
2. **Cross-pane messaging is NOT a drop-in swap from Claude `SendMessage` to `agy` `send_message`:**
   - Correction to `docs/research/2026-12-09-agy-migration-report-review.md` (line 149), which assumed porting `resolve-controller` + `SendMessage` to `agy`'s `send_message`:
   - `agy`'s `send_message` routes parent ↔ subagent / swarm peers inside one `agy` conversation tree/process, not arbitrary IPC between two independent `agy` processes in separate `herdr` panes. `ConversationService` (`~/.gemini/antigravity-cli/builtin/skills/conversations/SKILL.md`) exposes `CreateConversation`, `ListConversations`, `GetConversation`, and `UpdateConversation` — it has no RPC to inject a message into another live pane's conversation.
   - Cross-pane messaging between independent `herdr` panes running `agy` must go through **`herdr agent prompt <target-name> "<message>"`**. That eliminates `resolve-controller` PID/session lookup (since `herdr` routes by live agent name), **but** `herdr agent prompt` is terminal input rather than an out-of-band inbox: it rejects with `agent_blocked` if the controller is at an approval prompt, and collides/queues awkwardly if the controller is mid-turn or the user is typing in it.
3. **`agy`'s default terminal sandbox blocks `herdr.sock`:**
   - Inside `agy`'s default sandbox (`BypassSandbox: false`), `/home/caneff/.config/herdr/herdr.sock` is not mounted; `herdr agent list` fails with `server_not_running`.
   - Running `herdr` commands from `agy` panes without per-call `BypassSandbox: true` prompts requires whitelisting `/home/caneff/.config/herdr` in `agy`'s sandbox config.
4. **Detection manifest lags `agy` version (`agy.toml` 2026-10-05 / `agy 1.2.17` vs live `agy 1.5.27`):**
   - Core `working`/`idle` detection works today, but newer dialog wording could read as `unknown` instead of `blocked` until `herdr integration install antigravity-cli` drives state via `agy` hooks.

---

## 2. Notes on Claude's Review (`2026-12-09-agy-migration-report-review.md`)

Claude's audit of `2026-12-09-migrating-claude-flow-to-agy.md` made several valid corrections that should carry forward into any pilot:
- `herdr` is Chris's chosen interface, not a workaround to discard.
- `worker-dirty-stop.sh` (#1907) is a real invariant that must port to `agy`'s `Stop` hook (`decision: "continue"`), not be deleted.
- `agy`'s terminal sandbox is not a substitute for Claude's intent-judging auto-mode classifier (and headless `agy` can lift its own sandbox on this account).
- Eleven hooks emit `additionalContext`/`systemMessage`; `agy`'s `PostToolUse` can only *replace* the tool result without reading it, so those hooks require redesign (e.g., `PreInvocation` injection with state-file debouncing).
- Inside `run_workflow`, `parallel` cancels siblings on one failure, `ask` gates become `deny`, and box-load caps (`loop.py box`) are not built in.

Combined with the live `herdr` findings in section 1, the real architectural choice is between **three worker topologies**.

---

## 3. Worker Topology Comparison

### Option 1: Separate `agy` workers in separate `herdr` panes
*(One `herdr` pane per worker via `herdr agent start --kind agy`, `herdr integration install antigravity-cli`, cross-pane reporting via `herdr agent prompt`)*

- **Pros:**
  - **Full visual observability & direct steering in `herdr`:** Every worker appears in `herdr`'s sidebar with live scrollback and `blocked` badges; Chris can jump straight into any worker pane to approve a prompt or `Ctrl+C` it.
  - **Interactive `ask` gates survive:** Host-hazard prompts (`e2e.sh --main-monitor`, `taskkill obs64`) pause cleanly in that worker's pane instead of auto-denying.
  - **Strong blast-radius isolation:** One worker crashing, hanging, or compacting badly leaves sibling workers and the controller intact, and preserves its git worktree on disk for debugging.
  - **Fits existing `flow/lane/` + `runfile.py` model:** Box caps (`loop.py box`), `job-run` accounting, and worktree layout remain uniform; routing via `herdr agent prompt <controller-name>` retires PID/session scraping.
- **Cons:**
  - **`herdr agent prompt` is not an out-of-band inbox:** Rejects on `agent_blocked` and collides with active turns or user typing; requires retry/queue glue.
  - **False-`idle` trap:** `drain` and `merge-cleanup` cannot trust `herdr`'s `idle`/`done` state alone while background jobs or subagents are active.
  - **Higher maintenance & process footprint:** Keeps `implement-dispatch` / `merge-cleanup` / worktree management, requires whitelisting `herdr.sock` in `agy`'s sandbox, and runs a full `agy` TUI + Language Server per pane.
  - **No typed return schema:** Reports arrive as free-text prompt injections.

### Option 2: Native `agy` subagents / `/swarm` inside one controller `herdr` pane
*(Controller runs in one `herdr` pane; workers spawn via `invoke_subagent(..., Workspace="share"|"branch")` or `/swarm` and report via native `send_message`)*

- **Pros:**
  - **True out-of-band messaging & reactive wakeup:** `send_message` routes by `conversationId` cleanly even while the controller is busy or waiting; eliminates `resolve-controller`, `#2050` unreachable-name bugs, and `herdr.sock` sandbox friction for workers.
  - **Built-in isolated workspaces:** `Workspace: "share"` / `"branch"` creates and cleans up per-worker repo copies automatically, deleting most of `implement-dispatch`'s git/worktree machinery.
  - **Accurate liveness:** `manage_subagents(Action="list")` and `swarm(action="status")` report actual `working`/`waiting`/`stopped` state instead of screen-scraping a TUI footer.
  - **`/swarm` board & live model switching:** Workers sleep at zero cost when `waiting` and can switch models mid-conversation (`swarm(action="model")`) if quota/capacity runs low.
- **Cons:**
  - **Loss of per-worker `herdr` visibility:** All workers collapse behind one `herdr` pane; inspecting a worker means asking the controller or reading `~/.gemini/antigravity-cli/brain/<id>/transcript.jsonl`.
  - **Single point of failure + destructive cleanup:** A controller crash or bad compaction disrupts every in-flight worker; killing a subagent or swarm worker immediately deletes its `share`/`branch` workspace (unpushed WIP and post-mortem state vanish).
  - **Workflow caveats (if using `run_workflow`):** `parallel` cancels siblings on one failure unless wrapped, and any `ask` gate becomes `deny`.
  - **No built-in box caps & coarser subagent model picker:** `MACHINE-LOAD.md` / `loop.py box` caps must still be enforced externally; `invoke_subagent` exposes only `inherit | flash_lite | flash | pro` (no effort knob, though `/swarm` accepts exact model IDs).

### Option 3: Hybrid (`herdr` panes for repos/controllers + native `agy` subagents/`/swarm` underneath)

**Cons of splitting coding workers across both worlds:**
1. **Two worker runtimes to maintain:** Every slice must be classified ("subagent/`/swarm`" vs "`herdr` pane"), creating two dispatch paths, two debugging flows, two crash-recovery flows, and two workspace locations — the exact "two doors" pattern behind much of `docs/agents/friction-log.md`.
2. **Hides the main parallelism layer + triggers false-`idle`:** Inside a spec run, `herdr`'s sidebar still collapses 4–5 slices into 1 controller pane, and `herdr` marks that pane **`idle`** while the controller waits on subagents (`agy.toml:25-27`).
3. **Controller death still orphans the whole spec's in-flight slices:** Isolating per spec protects *other* specs, not the 4 slices inside *that* spec; dead controllers can't easily re-adopt orphaned `agy` `share`/`branch` subagents, and killing them destroys their workspaces.
4. **Mid-slice host/approval surprises break clean routing:** A "pure-code" slice that unexpectedly needs `BypassSandbox: true`, live Playwright, or an interactive `ask` cannot pop out into its own `herdr` pane.
5. **Workspace & `node_modules` path drift:** `agy`'s `share`/`branch` workspaces live in `agy`-managed paths outside the repo tree, breaking parent-directory `node_modules` resolution (`friction-log.md` lines 75, 97, 118, 129, 221) and `.claude/worktrees/` hook checks unless every worker pays fresh `npm ci` / `uv sync` or custom symlink bootstrap.
6. **Top-level `herdr` tax remains:** Because `drain` / parent controllers still coordinate spec controllers in `herdr` panes, you *still* have to whitelist `herdr.sock`, install `antigravity-cli` integration, guard `herdr agent prompt` against `agent_blocked`, and coordinate shared-box CPU/RAM across `~/.cache/spec-run/`.

**Where a narrow hybrid *does* work cleanly:** Keep **all coding/slice workers uniform** in one mechanism (`herdr` panes for controllers + slice workers), and use native `agy` subagents **only** for ephemeral, read-only/stateless fan-out (e.g., the 3 parallel review axes of `multi-axis-code-review`) that never need isolated git worktrees, `npm ci`, crash-resume, or host `ask` gates.

---

## 4. Reframing After Chris's Clarification (2026-12-09)

> Chris (2026-12-09): *"what i like about herdr is the UI where I have each repo open in one tab on the left side."*

This clarification changes the ranking dramatically. Chris values `herdr` as a **human repo-tabs UI** (one persistent left-sidebar tab per repo), **not** as a programmatic multi-pane worker multiplexer for 5 slices per spec.

With that constraint, the cleanest architecture is **not** Option 1 or the two-runtime hybrid — it is **Option 2 per repo tab** (clean separation of concerns):

- **`herdr` = human UI container only:** One persistent left-sidebar tab per repo (`agent-skills`, `grid-hunts`, `sudokupad-scripts`, `penpa-edit`, `twitch-rules-scroller`, etc.), each hosting one interactive `agy` session.
- **`agy` = all worker fan-out inside each repo tab:** One uniform worker runtime via `invoke_subagent(..., Workspace="share"|"branch")` or `/swarm` + native `send_message`.

### What disappears under this split
- **No `herdr` programmatic orchestration:** Retires `flow/lane/` (`implement-dispatch`, `resolve-controller`, `herdr.rs`, `sessions.rs`), `herdr agent prompt` collision/retry glue, `#2050` unreachable-name bugs, and `herdr.sock` sandbox whitelisting.
- **No two-runtime coding-worker split:** Every slice runs uniformly inside `agy`, while `herdr`'s left sidebar stays clean (one tab per repo instead of temporary worker panes multiplying).
- **Interactive host/OBS gates stay interactive:** The repo's top-level `agy` session runs interactively inside its `herdr` tab, so final live/OBS checks (`e2e.sh --main-monitor`, OBS restarts) still trigger interactive `ask` prompts and light up that repo's `blocked` badge in `herdr`'s sidebar.

### Only three remaining friction points to solve
1. **Sidebar status while subagents run:** `agy.toml` (lines 25–27) currently marks `agy` `idle` while background tasks or subagents run, even though `agy` prints `· N task(s)` in its footer. Adding a detection rule (or `herdr integration install antigravity-cli`) that marks active tasks `working` keeps the left-sidebar dots accurate.
2. **Per-slice inspection & crash survival:** Slices are inspected via the controller / `/swarm` board or `~/.gemini/antigravity-cli/brain/<id>/transcript.jsonl` rather than separate terminal panes, and workers should push WIP commits to their branch early so killing a subagent (or a controller crash) never loses unpushed work when `agy` deletes its `share`/`branch` workspace.
3. **Cross-repo box caps & `node_modules`:** Independent repo tabs don't see each other's subagents, so keep a lightweight shared `loop.py box` / `MACHINE-LOAD.md` check before fanning out, and handle `node_modules` / `.venv` setup inside `agy`'s `share` workspaces.

---

## 5. Concrete Questions to Measure in the Pilot

Under the "1 `herdr` tab per repo + native `agy` workers inside" architecture, the pilot is much simpler than porting `implement-dispatch` over `herdr`:
1. **Run one 3–4 slice spec inside a repo's `herdr` tab** using native `agy` `invoke_subagent(Workspace="share")` or `/swarm`, with four ported hooks (`block-dangerous-git`, `worker-dirty-stop` as `Stop`, `fast-forward-primary`, and one `teach-*`) plus the two canaries from `2026-12-09-agy-migration-report-review.md` section 5.
2. **Verify `share` workspace ergonomics** on a Node repo (`sudokupad-scripts` or `penpa-edit`) and a Python repo (`sudoku-kit` or `agent-skills`): `node_modules`/`.venv` availability, git branch push/PR creation, and clean recovery if a subagent fails.
3. **Check `herdr` sidebar UX:** Verify whether `herdr integration install antigravity-cli` (or a footer rule for `· N task(s)`) keeps the repo tab showing `working` while subagents run and `blocked` when the controller needs Chris.
4. **Measure weekly quota % and wall time** against a comparable Claude baseline run (go/no-go: every slice lands, both canaries block, and quota allows at least 3 such specs/week).

*(If instead piloting Option 1 — separate `herdr` panes per slice — additionally test `herdr agent prompt` contention under `agent_blocked`, `herdr.sock` sandbox whitelisting, and `is_idle` false positives on background jobs.)*
