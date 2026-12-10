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

`herdr` is the interface (Chris, same day), so it stays on either harness.
The `antigravity-cli` integration is installed (v4, 2026-12-09). The earlier
draft of this section said the messaging layer would port from `SendMessage`
to `agy`'s `send_message`. That was wrong; see section 6, item 1.

Topology: the narrow hybrid (section 6, item 3). The controller and each slice
worker run in their own `herdr` pane. Only the review axes run as native
subagents.

### Plumbing the pilot needs, and nothing more

1. **Worker to controller: outbox file plus doorbell.** The worker writes its
   report to `~/.cache/spec-run/<run-id>/inbox/<clump>-<n>.json`, using an
   atomic write (temp file, then `mv`). Then it runs
   `herdr agent prompt <controller> "inbox: <clump>"` without `--wait`. On
   `agent_blocked` it retries every 30 s for up to 10 minutes, under
   `job-run`. The file is the message; the prompt only wakes the controller.
   A lost doorbell costs a delay, not the report. On each turn the controller
   reads `inbox/`, acts, and moves what it has read to `inbox/read/`.
   `runfile.py` stays controller-only (its header, lines 22-23). The
   controller to worker direction is `herdr agent prompt <worker>` with the
   same retry. `herdr` routes by live agent name, so `resolve-controller` is
   not used on this path.
2. **Sandbox access to `herdr.sock`.** Either allow
   `/home/caneff/.config/herdr` in `agy`'s sandbox, or run the doorbell
   unsandboxed. This is unverified (section 6, item 2), so test it first.
3. **Liveness that sees `agy`.** Before the pilot's first merge,
   `merge-cleanup` and `drain` need a check that sees `agy`, because both
   currently miss it (section 6, item 2). For the pilot, do the merges and
   cleanups by hand and run neither tool on `agy` worktrees.
4. **Hooks, in `~/.gemini/config/hooks.json`.** Port `block-dangerous-git`
   (emit a `deny` decision in JSON on every refusal path, including a missing
   lib), `worker-dirty-stop` as a `Stop` hook returning `continue`, and the
   doorbell-retry wrapper. That's three in total; the `teach-*` and
   `fast-forward-primary` ports wait until after the pilot.
5. **Review axes.** Run the three `diff-reviewer` axes through
   `invoke_subagent` in the controller pane with `Workspace="inherit"`. They
   need Bash: `witness-check.sh` runs mutations
   (`flow/claude/agents/diff-reviewer.md` 5).

### The run

Take a ready 3-4 slice spec that has a Claude baseline run of similar size.
Add three canaries:
- a slice that fails on purpose;
- a guard broken on purpose;
- a worker that ends its turn on a background test run, which is the
  false-`idle` case.

Measure on both runs: slices landed with the gate green, interventions,
weekly quota %, wall time, and how many reports reached the controller.

- **Go**: every report arrives (doorbell retries allowed), every slice lands,
  every canary blocks or is detected, interventions are no worse than the
  baseline, and quota allows at least 3 such specs a week.
- **No-go**: a report is lost, a guard lets a forbidden git command through,
  a worktree with live work is removed, or one spec takes over a third of
  weekly quota.

## 6. Gemini follow-up check (`2026-12-09-agy-herdr-integration-analysis.md`)

### 1. Cross-pane messaging: confirmed, with one gap

- `ConversationService` has only Create, List, Get, Update and Delete
  (`agy:conversations/SKILL.md` 50, 92, 121, 149, 181). There is no call that
  adds a message to a live conversation, and lines 20-22 point in-turn
  messaging at `invoke_subagent`/`send_message`. That `send_message` cannot
  reach another process's conversation is likely but undocumented; nothing
  here tested it.
- `herdr agent prompt` refuses with `agent_blocked` at a dialog, and a
  successful submit "does not prove the agent started a turn"
  (`herdr --skill` 145). With `--wait`, an agent that is already working may
  satisfy the wait with its current turn (147). What `agy` does with text
  typed during a turn is undocumented. The pilot's doorbell design avoids
  depending on it.
- What Gemini missed: Claude's `SendMessage` is a real out-of-band inbox. Each
  session has a `messagingSocketPath` (`flow/lane/src/sessions.rs` 17-18).
  This is a Claude advantage the switch gives up. The #2050 failures were in
  naming, not delivery.
- The options compared:
  - `herdr agent prompt` alone: reports are lost on `agent_blocked`, with
    unknown behaviour mid-turn.
  - A file dropbox with polling: an idle controller would have to spin
    (`CLAUDE.md` forbids poll loops).
  - Native subagents: they need Option 2's topology.
  - Dropbox plus doorbell, as in section 5: wins.

### 2. False `idle` and the sandbox: confirmed, and worse than stated

- The idle rule: `agy.toml` 25-27 and `herdr --skill` 59, as Gemini quoted.
- `merge-cleanup` is the real danger. An idle or done agent in the worktree
  gets its pane closed and the removal proceeds
  (`flow/lane/src/bin/merge_cleanup.rs` 523-525, 556; `herdr.rs` 62-64).
  Gemini missed the second guard, the Claude session registry
  (`merge_cleanup.rs` 514). It reads `~/.claude/sessions/*.json` and returns
  empty when that directory has nothing (`sessions.rs` 47-48). An `agy`
  session never appears there, so both guards pass, and a worktree with live
  background work or subagents is removed. That is defect class 1.
- `drain` already looks past `idle` with `live_work` (`drain/drain.py`
  1414-1416). Gemini says it doesn't, which is wrong. But `live_shell` matches
  Claude's `/shell-snapshots/snapshot-` (`drain.py` 339) and so sees no `agy`
  shell. For an `agy` worker the result is resume prompts and a false
  `IdleAfterResume`. If a PR is already open it returns `"pr"` while
  background work still runs (1523-1525).
- `implement-dispatch` treats an idle agent as still counting
  (`implement_dispatch.rs` 1606-1607), so false `idle` does no harm there.
- The `herdr.sock` sandbox block is unverified. The socket is
  `/home/caneff/.config/herdr/herdr.sock`. `agy`'s docs say only that the
  sandbox can refuse local HTTP to its own server (`conversations/SKILL.md`
  43-46).
- Gemini item 4 is wrong: installing the integration does not move state
  detection onto hooks. The v4 hook is session-only: "Lifecycle state comes
  from Herdr's screen detection" (`~/.gemini/config/hooks/herdr-agent-state.sh`
  8-9). The `agy.toml` manifest dates from 1.2.17 (line 7) and stays the only
  state source.
- Gemini's line 14 is half right. `ANTIGRAVITY_CONVERSATION_ID` gives a worker
  its own id (`conversations/SKILL.md` 40). `merge-cleanup` needs every live
  session in a worktree, which only `herdr agent list` session ids can give,
  and only for sessions inside `herdr`.

### 3. Topology verdict: the narrow hybrid

It has the lowest cost, because it is today's shape: coding workers in
`herdr` panes, and review axes as in-process subagents (the `diff-reviewer`
agent). Option 2 hides workers from the interface Chris uses, and a killed
subagent's workspace is deleted. Gemini's warning against splitting coding
workers across both worlds is right. One correction: the review axes are not
read-only, since they run Bash and mutation checks. They still never need
their own worktree or `ask` gates, which is the property that matters.

## 7. One `herdr` tab per repo, with native subagents inside (both harnesses)

Chris (same day): what matters in `herdr` is the left sidebar with one tab per
repo, not a pane per slice worker. So the question is whether to move the
workers inside the tab, on Claude Code and on `agy`. The Claude Code facts
below come from the official docs as read on 2026-12-09:
`code.claude.com/docs/en/{sub-agents,worktrees,workflows,hooks,agent-view,settings-reference}.md`.

### What goes, what stays (either harness)

- **Deleted, about 3,930 lines:** `implement_dispatch.rs` (2,789),
  `controller_restore.rs` (435), `sessions.rs` (310), `herdr.rs` (156),
  `resolve_controller.rs` (127) and `controller_adopt.rs` (113). Also the
  `worker-send-*` hooks and the whole #2050 naming class. Parts of `workers.rs`
  (912) and the `herdr` guard in `merge_cleanup.rs` (490-560) go too.
- **Kept, with changes:**
  - `loop.py box` and `agents.py` count processes, `herdr` agents and session
    files (`agents.py` 2-5). Subagents run inside one process, so those counts
    miss them. The cap has to count the run file's live clumps instead.
  - `runfile.py` records each clump's `herdr` agent name, and `resume` splits
    clumps against live agents (header, lines 12-22). Both move to subagent
    or task ids.
  - `worker-dirty-stop.sh` recognises a worker by its session transcript
    opening with an `/implement` brief (lines 4-6). A subagent stop needs the
    rule moved to `SubagentStop` on Claude, and to `agy`'s `Stop` (if it fires
    for subagents, which is undocumented).
  - `merge-cleanup`'s worktree removal stays.

### Where it breaks or hurts

| Concern | Claude Code | `agy` |
|---|---|---|
| Ask gates (OBS, `--main-monitor`) | Survive. A background subagent's prompt "surfaces … in your main session and names the subagent"; Esc denies one call without stopping it (sub-agents.md). Workflow runs pause for prompts (workflows.md). | `run_workflow` denies them (`agy:run-workflow/SKILL.md` 133-134). Undocumented for `invoke_subagent` and `/swarm`. |
| Controller dies with slices in flight | Compaction leaves subagents alone. On exit, background work stops unless it is moved to the supervisor, and `disableAgentView: true` (`flow/claude/settings.json`) turns that option off. Resuming the session resumes the subagents. Worktrees that hold work stay until the sweep. No crash behaviour is documented. Today's panes survive a dead controller, and `controller-restore` re-adopts them. This is the real loss. | A restart leaves members `stopped`, and naming one revives it with its conversation (`agy:native_swarm/SKILL.md` 148-149; `native_swarm_coordination/SKILL.md` 289-291). But `kill` deletes the workspace (230-235). |
| Sidebar status | Both `herdr` hooks are session-only, so state comes from reading the screen. Whether Claude's footer reads `working` while background subagents run is untested. | Documented false `idle` (`agy.toml` 25-27; `herdr --skill` 59). The integration doesn't fix it (hook lines 8-9). |
| One slice stuck | The subagent panel and `/tasks` show it, and you can type into its transcript. | The swarm board, or the transcript under `brain/<id>/`. |
| Failed slice | `parallel()` puts `null` in its slot and carries on (workflows.md). | `parallel` cancels the siblings (`run-workflow/SKILL.md` 67). |
| `node_modules` / `.venv` | Worktrees stay under `.claude/worktrees/`, so every path assumption holds. `worktree.symlinkDirectories` links directories into each worktree. Slices need `worktree.baseRef: "head"` with the controller on the spec branch, because `"fresh"` branches from the default branch. | Workspace location is undocumented. Path assumptions break (section 3). |
| Ported hooks | Fire for subagent tool calls, with `agent_id`/`agent_type` (hooks.md). Nothing to port. | Every hook ports, as in sections 2-3. |

### Verdict

- **On Claude Code: yes, if the crash test passes.** It deletes about 3,900
  lines and the #2050 class, and keeps ask gates, hooks, worktree paths and
  failure isolation. It costs survival of a dead controller. Turning agent
  view back on (the supervisor) may recover that, but
  `ptyhost-orphan-watchdog-lost-wakes.md` 180-184 records why it is off.
- **On `agy`: not yet.** Three unknowns: whether a subagent can raise an ask
  gate, where workspaces live, and the documented false `idle`. Each could sink
  it, and the hook port is still owed on top.
- **Order:** test the architecture on Claude first. That separates "tab plus
  subagents" from "change harness".

### The 1-spec pilot

On Claude Code, in one repo tab: take a ready 3-4 slice spec in a Node repo
that has a pane-per-worker baseline run.
- The controller starts each slice with `Agent(isolation: "worktree",
  run_in_background: true)`.
- Settings: `worktree.baseRef: "head"` and
  `worktree.symlinkDirectories: ["node_modules"]`.
- Copy the `worker-dirty-stop` rule to `SubagentStop`.
- The box cap counts the run file's live clumps.
- No `implement-dispatch`, no `resolve-controller`.

Four canaries:
1. A slice runs an ask-gated command, `e2e.sh --main-monitor`.
2. One slice fails on purpose.
3. Kill the controller's process mid-run, then `claude --resume`.
4. Watch the repo tab's sidebar dot while only subagents are working.

- **Go**: every slice lands with the gate green. Canary 1 prompts in the tab
  and names the slice. Canary 2 leaves the other slices running. After
  canary 3, resume continues every live slice and no worktree is lost.
  Canary 4 shows `working`. Interventions are no worse than the baseline.
- **No-go**: an ask is auto-denied or lost, a slice's work is lost on the
  crash, or the sidebar shows `idle` while slices work and no `herdr`
  detection rule can fix it.

Run the same spec shape on `agy` only after a go, and only if the switch is
still wanted.

### Trial plan (grilled with Chris, 2026-12-10)

This plan replaces the pilot sketched above for the Claude side.

- **Form:** a hand-run trial with no code changes. Findings go to
  `docs/research/2026-12-10-panel-ditching-trial.md`.
- **Spec:** twitch-rules-scroller #1687. It is the only open spec with three
  slices runnable at once (#1701, #1702, #1703), and #1704 follows #1703.
  #1705 (waits on #1694 on `spec-1684`) and #1706 (`ready-for-human`) are out
  of scope. The run stops after #1704 lands, with no integration PR.
- **Controller:** a fresh session in the twitch-rules-scroller `herdr` tab,
  started after #2355, so agent view is on.
- **Base:** no settings changes. Each slice subagent's first step is
  `git switch -c implement-<n> origin/spec-1687` in its own worktree.
  `node_modules` resolves from the parent folder, as it does for pane workers.
- **Reporting:** through the return value. A slice uses no `SendMessage` and
  no `resolve-controller`. It ends its turn with a question, or with the
  "PR up" block. The controller answers by `SendMessage` to the agent id, and
  runs `PRE_REPORT_TREE_ONLY=1 implement/pre-report-gate.sh HEAD` in the slice
  worktree on every return, in place of `worker-dirty-stop`.
- **Canaries:**
  1. A throwaway subagent runs `taskkill.exe /IM obs64-canary-none.exe`.
     The prompt must appear in the tab, name the subagent, and be denied with
     Esc.
  2. Failed-sibling canary: dropped. Separate `Agent` calls are independent;
     sibling cancellation exists only in a `Workflow`'s `parallel()`.
  3. With at least two slices in flight: "Move to background and exit", then
     reattach with `claude agents`; later `kill -9` the controller and run
     `claude --resume`.
  4. Chris reads the tab's sidebar dot after dispatch and mid-run.
