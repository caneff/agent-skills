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

## 4. Runtime probes for `#3019` (`agy` 1.6.0, 2026-12-18)

All three probes passed on 2026-12-18 against `agy 1.6.0` on this box.

### P1 — Trust skip via `--settings` (PASS)

- **Setup:** created a fresh detached linked worktree at `/tmp/p1-probe-wt-q2egspcy` (not in `~/.gemini/antigravity-cli/settings.json`'s `trustedWorkspaces`), recorded SHA-256 of `~/.gemini/antigravity-cli/settings.json` (`1ef34ed2614a`) and `flow/agy/settings.json` (`bdf4ba56f663`).
- **Control command:** `agy` started interactively in a 40×120 PTY with `cwd=/tmp/p1-probe-wt-q2egspcy` (no `--settings`).
  - **Observed:** displayed the trust prompt (`Accessing workspace: /tmp/p1-probe-wt-q2egspcy` / `Do you trust the contents of this project?` / `> Yes, I trust this folder` / `No, exit`). Terminated without answering; both settings files stayed byte-identical.
- **Probe command:** `agy --settings '{"trustedWorkspaces":["/tmp/p1-probe-wt-q2egspcy"]}'` started interactively in the same PTY setup and worktree.
  - **Observed:** skipped the trust prompt completely and opened directly to the interactive prompt (`Antigravity CLI 1.6.0`, `> Accept-edits mode: file edits auto-approved`). Both `~/.gemini/antigravity-cli/settings.json` (`1ef34ed2614a`) and `flow/agy/settings.json` (`bdf4ba56f663`) stayed byte-identical.

### P2 — Command-shell process shape (PASS, with `argv` caveat for `#3015`/`#3018`)

- **Command:** `ps -o pid,ppid,pgid,sid,tty,stat,comm,args --ppid 3397460` and `readlink /proc/<pid>/cwd` plus `/proc/<pid>/cmdline` against the host `agy` process (`pid=3397460`, `ppid=5123`, `sid=5123`, `tty=pts/6`).
- **Observed (plain `agy` pane `run_command`):**
  - `pid=1448025 ppid=3397460 pgid=1448025 sid=1448025 tty=pts/0 stat=Ss+ comm=bash argv=['bash', '-c', '...']`
  - `/proc/1448025/cwd` = `/home/caneff/.agents/skills` (the host workspace).
  - On the final simple command in the same `bash -c` invocation, bash exec-optimized into `comm=ps` (`pid=1448025 sid=1448025 tty=pts/0 stat=Rs+`).
- **Observed (`Workspace: "share"` subagent `run_command`):**
  - Worker `#3010`: `pid=1439445 ppid=3397460 pgid=1439445 sid=1439445 stat=Ss+ argv=['setsid', '-w', 'bash', ...]` with `/proc/1439445/cwd` = `/home/caneff/.gemini/antigravity-cli/worktrees/7095d03c-9911-4e6c-9985-986fcfac1e1b/subagent-Worker-3010-self-0da5fe04`.
  - Worker `#3014`: `pid=1444941 ppid=3397460 pgid=1444941 sid=1444941 tty=pts/27 stat=Ssl+ comm=cargo` with `/proc/1444941/cwd` = `/home/caneff/.gemini/antigravity-cli/worktrees/7095d03c-9911-4e6c-9985-986fcfac1e1b/subagent-Worker-3014-self-d39da996`.
- **Observed (non-command children of `agy`):**
  - Persistent MCP servers (`uv`, `NvBroadcastMCP`, `python3`, `npm exec mcp-remote`) and transient hooks (`sh -c python3 ...`) all inherit `agy`'s session and TTY (`sid=5123`, `tty=pts/6`, `pid != sid`), with `cwd` under the host workspace or plugin dir.
- **Detection rule for `#3015` and `#3018`:** a live `agy` command shell is a **direct child of the `agy` PID** (`ppid == agy_pid`) that is its **own session leader** (`pid == sid`, i.e. `sid != agy_sid`, allocated its own PTY) with `/proc/<pid>/cwd` equal to or inside the target worktree. Do **not** filter on `comm == "bash"` or `argv[0] == "bash"`: `bash -c` exec-optimizes single or final simple commands, replacing `argv[0]` with the exec'd binary (`setsid`, `cargo`, `ps`, etc.).

### P3 — Subagent worktree trust (PASS)

- **Command:** spawned two `invoke_subagent(TypeName="self", Workspace="share", Model="flash")` workers (`#3010`, `#3014`) whose worktrees sit at `~/.gemini/antigravity-cli/worktrees/7095d03c-9911-4e6c-9985-986fcfac1e1b/subagent-*` (outside `/home/caneff/.agents/skills` and absent from `trustedWorkspaces`), then checked `~/.gemini/antigravity-cli/settings.json` mtime/hash and each subagent's `transcript.jsonl`.
- **Observed:** both subagents immediately read files and executed `run_command` tools in their worktrees with zero trust prompts; `~/.gemini/antigravity-cli/settings.json` remained unchanged (mtime `2026-12-18 06:46:27`, SHA-256 `1ef34ed2614a`, no `worktrees/` entry added).

## Not probed

- Whether `Model: "inherit"` inside a parent running `gemini-pro-orchestrator-neon`
  preserves Orchestrator hand-offs in the child subagent or flattens to a single
  model.
- Whether `agy -p --agent diff-reviewer --model gemini-4-neon-high` honours
  `flow/agy/agents/diff-reviewer.md`'s frontmatter and tool restrictions.
