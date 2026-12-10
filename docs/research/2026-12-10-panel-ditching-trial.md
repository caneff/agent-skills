# Panel-ditching trial: spec #1687 with slice workers as background subagents

Hand-run trial of `2026-12-09-agy-migration-report-review.md` § 7, "Trial
plan" (Chris, 2026-12-10). One controller session in the
twitch-rules-scroller `herdr` tab runs `/implement-spec 1687` as a typed run.
Each slice worker is an `Agent(general-purpose, sonnet, isolation: worktree,
run_in_background)` subagent instead of a `herdr` pane. No code or settings
changed.

## Go / no-go

- **Go:** every slice lands with its gate green; C1 prompts in this tab
  naming the subagent; the C3 recovery loses no work; C4 shows `working`;
  Chris intervenes no more often than in a pane-per-worker run.
- **No-go:** an ask is lost or auto-denied, a crash loses work, or the
  sidebar shows `idle` while slices work.

## Setup

- Run id `spec-1687-trial-20261210`, slots 3, run file
  `~/.cache/spec-run/spec-1687-trial-20261210.json`. The controller pane
  (`wC:p8`) has no `herdr` agent name, so the run file's controller is `-`.
- `spec-1687` pushed off `origin/main` at `b00444b7`; worktree
  `.claude/worktrees/spec-1687`.
- Exploration pass: 12 decisions, 0 contradictions (all not yet built, each
  owned by a slice).
- Scope: #1701, #1702, #1703 at once, then #1704. #1705 and #1706 left alone.

## Timeline

All times 2026-12-10, -05:00.

- **06:40 controller ruling: hold overridden.** `loop.py dispatch --free 3`
  picked only #1701 and held #1702 and #1703 `over deploy.mjs` (all three
  slices name it). The trial plan rules the three run at once, so all three
  were dispatched; expected cost is a `deploy.mjs` conflict at the second
  and third slice merges. Not a subagent finding: a pane run would have hit
  the same hold.
- **06:41 dispatch** #1701, #1702, #1703 as background subagents. Each got a
  worktree at `.claude/worktrees/agent-<id>` (locked), all at `b00444b7`.
  The `Agent` result returns the agent id but no worktree path: found with
  `git worktree list`. Registered with `runfile.py clump --agent <id>`.
  `loop.py box --live 3`: ok.

- **06:42 C1 dispatched**: a background subagent (sonnet, no isolation)
  told to run `taskkill.exe /IM obs64-canary-none.exe`.
- **~06:47 C1 returned**: the command ran. Exit 128, `ERROR: The process
  "obs64-canary-none.exe" not found.` One tool call took 326 s of agent
  time, far longer than one `taskkill.exe` call, so the call may have waited
  on a prompt that was then approved. Whether a prompt appeared, and who
  answered it, waits on Chris's account.
- **~06:46 #1702 interim stop**: the subagent ended its turn "waiting on its
  own background work" (26 tool calls, 4.7 min). The notification says the
  same task id notifies again when that work finishes. Not a question; no
  action taken.

## Canary results

- C1 (ask gate): **not a pass yet.** The plan wanted the call denied with
  Esc; it ran instead. Open: did a prompt appear in the tab, did it name the
  subagent, and was it approved by hand or let through by the auto-mode
  check? If no prompt appeared, the canary tested auto mode's check, not
  whether a subagent's prompt surfaces, and a rerun needs a command the
  session's permission rules ask on, or a session out of auto mode.
- C3 (controller death): pending.
- C4 (sidebar dot): pending.

## Verdict

Pending.
