# Operations detail (read when dispatching agents, running long jobs, or merging)

Pointer target for `flow/RULES.md` § Work, for a session doing this with no
`implement` skill loaded; that skill carries the dispatch,
review and merge procedure themselves. One lane: dispatch, control, wait,
status, merge preconditions, end. § Adding a loop, unlike the lane,
applies with any skill loaded. Terms as `~/.agents/skills/GLOSSARY.md`
defines them.

## Dispatch

- A ticket becomes a worker through `implement-dispatch`
  (`implement/references/dispatch.md`). Why from the dispatcher: a claim made
  from inside the workspace let two sessions dispatch one ticket, and a
  brief sent before the trust dialog is accepted lands in it.
- **The commit-identity guard.** The harness states my email so you can tell
  which issues, PRs and commits are mine; that is identification, not a git
  identity, so never set `user.email`/`user.name` to it. GitHub's
  email-privacy block rejects a push committed as that address, and undoing
  it takes a gated history rewrite. `implement-dispatch` installs the guard
  (`flow/lane/hooks/commit-identity-guard.sh`,
  `flow/lane/hooks/commit-identity-guard-pre-push.sh`) beside the repo's hooks and
  unconditionally makes `pre-commit` *and* `pre-push` its own wrapper: a
  foreign hook at either slot is never trusted by its text, only taken
  over — moved under a stable name (`pre-commit.foreign` /
  `pre-push.foreign`), forced executable, and run by the wrapper before the
  wrapper always runs the guard itself
  (`flow/lane/src/bin/implement_dispatch/guard/`, `install_identity_guard`,
  #1009). `pre-commit` alone never fires on a rebase or cherry-pick that
  replays a commit under a different identity, so `pre-push` re-checks every
  commit about to be pushed against the same checkout-configured
  `user.email` and the same `COMMIT_IDENTITY_OVERRIDE` escape (#1006).
  A suite that writes its identity into a real checkout matches itself, so
  the comparison alone passed it (#1728: `t <t@t>` on a worker's commit; the
  writer was not reproduced, and the guard did not stop it because the
  checkout's own config held the fixture identity at commit time). Both hooks
  now also refuse a checkout whose config holds a test-fixture identity
  outside every temp root, and `pre-commit` also compares the author and
  committer *name* to `user.name`. Suites take their identity from one helper
  per language; `tests/fixture-identity-sites.test.sh` fails any other writer.
  A repo with a `.pre-commit-config.yaml` gets `pre-commit hook-impl` as that
  foreign hook in both slots, so its framework hooks run beside the guard;
  `pre-commit` itself never owns `.git/hooks` (#1641). No `pre-commit` on
  `PATH` fails the hook naming the tool. `pre-commit install` in such a repo
  makes dispatch refuse, naming the fix: `pre-commit uninstall -t pre-commit
  -t pre-push`, then dispatch again.
  After the workspace is made and before the worker starts, dispatch checks
  that the hooks git runs *there* are these two wrappers and guards, and
  refuses otherwise: a relative `core.hooksPath` resolves per worktree
  (#2421). A subagent's worktree does not exist at dispatch, so dispatch
  rewrites a relative `core.hooksPath` that names a directory inside the
  primary (husky's `.husky/_`) as that directory's absolute path in the
  primary's shared config, then installs the guard there; husky's `npm
  install` sets the relative value again and the next dispatch corrects it
  (#3228). A relative path naming no such directory refuses. Every worktree
  then runs the primary's copy of a husky hook script, not its own branch's.
  `block-dangerous-git.sh` refuses the flags that skip hooks.
- **The agent-model guard.** A bare Agent call inherits the session's model,
  so explore/lookup passes `sonnet` and review/diagnosis `opus`. The guard is
  the `agent-model` mod (`flow/mods/agent-model/`): it rewrites a bare or non-`sonnet`/`haiku` Explore
  call to `sonnet`, passes `fork` and a type whose agent file sets its own
  `model`, and denies any other bare call. Rubric:
  `~/.agents/skills/flow/claude/subagent-tiers.md`. Why: a bare call runs a
  lookup on the session's own, most expensive model.
- A subagent in a shared session never calls EnterWorktree: the pin is
  session-wide and re-pins everyone. Create with `git worktree add`, work via
  absolute paths and `git -C`, pass `--repo` to every `gh` call. Why: an
  EnterWorktree that lands in a path that already exists is someone else's
  tree.
- Subagent or hook `cwd` question: before the docs, read
  `docs/research/2026-12-13-pane-removal-feasibility.md`.
- No agent launch carries a permission-skipping flag (`flow/RULES.md` § Work).
  Why: the permission prompt is the only stop between an agent and an
  irreversible command.
- Before every launch on this box, check `uptime` and `free -g`. Background
  runs share one 32-core, 39 GB WSL box with other agents; count every
  agent that is not idle or done against a 28-agent cap (#3113: idle and
  done sessions do not count). `python3 implement-spec/agents.py live` prints
  that count (herdr's working panes plus the claude/agy processes no pane
  accounts for) and refuses on an unreadable `ps` or herdr;
  `implement-dispatch` holds the larger of it and the run files' unsettled
  clumps to the cap. A brief that asks an
  agent to run solves, builds or test gates states the worker count and a
  wall-clock ceiling. Why: three reviewers each defaulting to 8 workers is
  24 cores for one diff. `job-run` checks free memory itself.
- One file has one writer per run. With two workers live on one repo the
  controller names who owns each file; a change inside another worker's
  file reaches you as verbatim text the controller hands you to paste, or
  waits for that worker's PR — never as your own edit. Why: two writers on
  one file is a conflict nobody owns.
- Commit working code as soon as it runs and before launching a long job,
  staging only your own files. Why: another agent may be committing to the
  same branch.

### Herdr configuration

Before you change or debug herdr itself (worktree path, plugins, the `claude`
integration, the host terminal, toast clicks): read `herdr-config.md`.

## Control

- **Follow-up parts.** A builder that gets follow-up parts for a round keeps a list of every part and confirms each one is in the code before it starts the round's full check or commits, because parts sent while a job was running get dropped and leave the check results stale. (Promoted from the weekly-retro inbox, Chris 2026-11-23.)
- **A state-changing call goes alone.** A `SendMessage`, or a Bash call that
  changes state (a merge, a push, a relabel), is the only tool call in its
  response, never in a parallel batch with other calls. So is a background
  launch and any call a hook rewrites (job-run wrapping). Why: in auto mode the
  classifier gave no verdict on such a call when it shared a batch, and each
  one went through when reissued alone (penpa-edit controller, #2153; the
  second-model pass launched beside Agent calls, #1697; a sibling of a
  background or hook-rewritten launch, four sessions, digest 2026-12-06).
- The dispatching session is the worker's **controller**: what passes
  between them is `implement/SKILL.md` § Control, and what the controller
  escalates to me is
  `~/.agents/skills/implement-spec/references/rulings.md` § Before a controller
  rules.
- A subagent worker returns its report as its final message; that return
  wakes the agent that spawned it. It sends no `SendMessage` to its spawner.
  A teammate (a named, long-lived session) still reports with `SendMessage`
  to the agent that sent the brief, by that agent's name, as the last act of
  its turn — never to team-lead or main by default. If that agent has
  exited, it sends the report to the controller, naming in the first line
  whose work it is and that the spawner was gone. Why: a report is never
  dropped because its addressee died.
- A worker spawns nested subagents only for its review wave (three
  reviewers, `multi-axis-code-review`); any other task too large for one
  agent is reported as such and stopped. A nested agent that stopped with a
  background shell of its own live reports to the top-level session instead
  of its spawner, and that session forwards the report to the worker by
  `SendMessage` (`implement/references/controller-variants.md`).
  Why: otherwise the work is lost.
- Spawning a teammate I can enter, entering one, and handing it an image
  (save a file, message the path): `docs/research/2026-09-28-teammate-attach.md`.
- **A session a restart cut off is re-prompted** (#2901). herdr restores
  each pane with `claude --resume`, which leaves a session that was
  mid-turn idle. The `resume` `SessionStart` hook
  `flow/claude/hooks/restart_reprompt.py` sends that session one
  `herdr agent prompt` naming the restart time and the last tool call.
  Its header states the conditions. `~/.local/state/restart-reprompt/log`
  lists what it prompted and what it found cut off but could not prompt.

## Wait

- The controller never polls a worker. Its wait is going idle: a subagent
  worker's return (or a teammate's `SendMessage`) wakes an idle controller as
  its next turn about a second after it. While the controller is inside a
  tool call the message is held, unseen, until that call returns, so it
  never sits in a long tool
  call (a long sleep, a blocking `TaskOutput`) while workers are out. Why: polling loops
  and "are you done?" messages cost turns and interrupt the worker; measured
  on the socket fan-in prototype (#778).
- **Waiting on an ad-hoc `agy` pane** (#3015): never poll or block on raw
  `herdr agent wait --until idle` (wakes early on background shells). Run
  `job-run --name wait-<agent> -- python3 ~/.agents/skills/implement/agy_wait.py <agent> --worktree <path> [--branch <branch>] [--done-file <path>] [--timeout <seconds>]`.
  Exits at once on `blocked`. `idle` and `done` alike wait out live `job-run` /
  `agy` command shells (#3019 P2) first, since herdr answers `done` for a turn
  that ended in an unwatched tab (#3184); then it exits on `--done-file`/PR,
  `idle`/`idle_no_pr`, or `done`.
- A worker that stops without reporting is a subagent whose return wakes the
  controller. Why: in the #781 trial two workers finished without reporting
  and the run stalled ~4 h unseen (#820). The registered `SubagentStop` hook
  `subagent-stop-hold.py` keeps a worker that stops with a ticket open, no PR
  and no question running once; its header states the contract. The
  dirty-sha guard (#2715) is the registered `Stop` hook `dirty-sha-stop.sh`:
  a session may not report HEAD's sha over a dirty tree.
- Long-running job: run it under `job-run --name <n> -- <cmd>` — output and
  exit survive a kill, and `job-run --status <n>` answers alive / finished /
  killed. `job-run` records the session that started it, and the `job-wake`
  mod (`flow/mods/job-wake/`) watches each run its own session started,
  however the command was spelled. When the Bash result carries a
  `job-wake: watching <n>` line, end the turn: the mod submits a one-line
  prompt when the job ends, is killed or prints a failure line, naming the job
  and its `--status` line. The matched line, the progress path and the end of
  the output sit in a row beside it that only the model reads. A run a
  subagent or teammate
  started with `job-run` in its own Bash command, or as a background call
  the hook wraps, wakes that agent by message (#1902). The lead gets the
  wake, naming the agent and why, when the agent is gone, failed, was
  killed, refuses the message or cannot be looked up. A `job-run` a script
  starts, or a spelling the mod does not read, names no agent, and its
  run wakes the lead as before (`LAUNCH` in
  `flow/mods/job-wake/hooks/launcher.ts`).
  When the result carries no such line, the mod is not loaded or has not
  seen the run yet: launch
  `job-run --wait <n>` as a `run_in_background` Bash call right after
  starting the job. It blocks until the run ends, prints the `--status` line
  and wakes the session; exit 13 means the wait was interrupted, not that
  the run ended. A `run_in_background` call also raises the harness's own
  completion notice, so one job's end can start two turns: they are the same
  event. A sharded run of several `job-run` processes starts each with the
  same `--group <name>` (rule: `job-run --help`), not once per member.
  `job-run` closes the job's stdin, kills it at a default time limit
  or over a default memory cap, refuses a launch whose cap does not fit in
  free memory, and refuses a `sh -c` script ending in `&` (rules and
  overrides: `job-run --help`). A job meant to run longer than that limit is launched as its own
  `job-run --name <n> --timeout 0 -- <cmd>`, which the background-job hook leaves
  alone; a hook-wrapped call cannot be given another limit. A job that needs
  more than the default memory cap is launched the same way, with
  `--memory <n>G`.
  Why: a plain background run loses its output and exit code when its
  shell is killed, a lost completion notice leaves an idle session asleep
  (ADR 0003), and a Monitor expires and needs re-arming (#1223 reports 30
  minutes and about 15 re-arms over one multi-hour hunt).
- Append a completion line to a progress file (e.g. `PROGRESS.md`) after
  every step and read it on wake; never stage or commit it. End the turn
  instead of blocking (`flow/RULES.md` § Work): a block-in-turn wait spins on
  no-op calls. If a notification is lost, the next real
  event — a message, the progress file on wake — catches it. Why: a spin is
  invisible; every liveness signal reads healthy while it burns.
- A watch on a background job matches failure signatures
  (the `SIGNATURE` in `flow/mods/job-wake/hooks/signature.ts`) and process exit, not only
  the success line — and never a per-item line inside a sweep. The
  `job-wake` mod is that watch for a `job-run` job; one written by hand
  follows the same rule. Report a
  crash, zero yield, UNKNOWN or failed verification to Chris before another
  attempt; never retry the same configuration silently. Why: a per-item
  match fires on the first item and reads as finishing; a success-only
  watch sleeps through a crash.
- A message that arrives while work is running changes that work. Read
  it when it wakes you or when your current tool call returns. If it
  changes a run's parameters, kill the run and restart with the new ones;
  if it adds to a deliverable, fold it in and grep the deliverable for it
  before reporting done. Why: a message read after the run is a run done
  twice.
- Scratch has one convention: what must survive (a run's scripts, logs,
  outputs, intermediate files) goes in the repo's git-ignored
  `.scratch/<run-or-task>/`; a durable cache in `~/.cache/<tool>/`; the
  session scratchpad (`/tmp/claude-<uid>/`) only for a throwaway that need not
  survive a WSL restart. Never anywhere else under `/tmp`: the `tmp-redirect`
  mod (`flow/mods/tmp-redirect/`) denies a Bash `>`, `>>`, `tee` or
  `-o`/`--output` target there, and names `.scratch/`. Parallel workers each
  get their own filename. Why: a name unique only inside one session
  scratchpad is not unique, and `/tmp` is wiped on restart.
- A long unattended fetch or search writes each result to disk as it lands
  and skips what is already there on restart. Why: a crash then costs one
  item rather than the run.
- No PushNotification toasts and no new desktop notifications; attention is
  batched. Why: each toast interrupts me for something not yet actionable.

## Status

- Status comes from the machine, never the terminal tail: for a subagent
  worker `python3 ~/.agents/skills/implement-spec/runfile.py resume` (herdr
  lists no subagent), then HEAD, `ls-remote`, `gh pr list`; for a herdr pane
  `herdr agent get` and the sessions registry. Detail:
  `~/.agents/skills/flow/claude/agent-status.md`. Why: a cached screen with
  unchanged text looks the same for a working worker and a dead one.
- When I ask "status" or "why is this taking so long", answer in three lines
  — what each worker is on, what blocks, and the cut line that ships now —
  from evidence just checked, never from what you told a worker to do. A
  second ask means the first answer had nothing in it. Cut scope and split
  the rest into follow-up tickets when I say cut, or when the honest status
  is that it is overrunning. Why: an answer built from what a worker was told
  restates the plan, not the state.

## Merge preconditions

A merge — the controller's, or the line handed to Chris — names its repo
with `--repo owner/name`, and runs only after `gh pr view` shows the PR
not-draft and `CLEAN`. Why: without `--repo`, `gh` resolves the PR number
against whatever repo the current directory belongs to, and a draft or
non-CLEAN PR either fails the merge or lands on a conflict. The full merge
procedure is `implement/SKILL.md`'s, as the end section below says; these
two preconditions sit here as well so the teaching hook
`hooks/teach.sh` can show them, on the first `gh pr view` or
`gh pr checks` of a session, to a session with no implement skill loaded.

## End

- The merge preconditions (§ Merge preconditions) are what a session with
  no skill loaded needs; the review loop, the merge and its `Closes` check
  are `implement/SKILL.md`'s alone.
- The controller follows every merge with
  `merge-cleanup --repo <primary checkout> [--unlock-agent <agent id>] <branch>`
  (`--unlock-agent` for a subagent's locked worktree, its id the folder name
  `agent-<id>`; `--help` for PR/URL, `--sweep` and `--reap`). The sweep
  shows its plan and asks
  before deleting; `--yes` answers for an unattended run. It removes the
  workspace, deletes the branch local and remote (the tip stays under
  `refs/deleted/<branch>@<short sha>`; `git branch <branch>
  refs/deleted/<branch>@<short sha>` restores it), and fast-forwards the
  primary checkout. Its live-worker
  guard reads the run files: a clump with no "PR up" recorded, or a run file
  it cannot read, refuses. Why: nothing else cleans up after a merge, and
  worktrees pile up.
- A controller that died mid-run never makes that call, so its worker's
  workspace is stranded. `merge-cleanup --reap --repo <primary checkout>`
  lists that one repo's `implement-*` workspaces with a disposition each and
  removes nothing; `--yes` then tears down the landed, clean, dead ones
  through the same single-branch path. It has no `--discard` and no
  `--force`: a workspace holding work, a live session, or an unmerged branch
  is named and skipped. Why: nothing else reaps after a dead controller, and
  a reaper that could override a guard would be a sweep.

## Adding a loop

Answer these before you add a timer, a scheduled job or a tool that files
tickets. Put the answers where the loop is described: its ticket or spec, or
its header.

1. What triggers it?
2. What does it read, and what does it write?
3. What does it trigger next?
4. Where does a human re-enter?
5. What stops two runs doing the same work?
6. For a ticket source: what stops it filing the same ticket twice?

Why: `backstop` and the Gemini audit each answered the duplicate question
separately, after a failure.
