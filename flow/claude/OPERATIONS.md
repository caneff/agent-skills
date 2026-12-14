# Operations detail (read when dispatching agents, running long jobs, or merging)

Pointer target for `flow/RULES.md` § Work, for a session doing this with no
`implement` or `implement-spec` skill loaded; those skills carry the dispatch,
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
  (#2421). A `--subagent` dispatch has no worktree yet, so it refuses a
  relative `core.hooksPath` instead. `block-dangerous-git.sh` refuses the
  flags that skip hooks.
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
  tree. (A worker's own `pwd` and branch check is `implement/SKILL.md`'s.)
- Before you ask the Claude Code docs how subagent workers behave (nesting,
  background jobs, resume, agent view, a hook's input or `cwd`), read
  `~/.agents/skills/docs/research/2026-12-13-pane-removal-feasibility.md`.
  Why: the same question was dispatched three times in one week (#2634).
- No agent launch carries a permission-skipping flag (`flow/RULES.md` § Work).
  Why: the permission prompt is the only stop between an agent and an
  irreversible command.
- Before every launch on this box, check `uptime` and `free -g`. Background
  runs share one 32-core, 39 GB WSL box with other agents; count every
  working Claude session against a 28-session cap, sessions you did not
  start included (idle and done do not count — the cap protects cores).
  `implement-spec/agents.py`'s counter, behind `loop.py box`, is the
  reference: herdr's working panes plus every
  `claude` pid no pane resolves to; without herdr, `ps -eo comm= | grep -cx
  claude` (`ps aux | grep -c '[c]laude'` over-counts more than 2×). Keep the
  sum of per-process `ulimit -v` caps under about 24 GB. A brief that asks an
  agent to run solves, builds or test gates states the worker count and a
  wall-clock ceiling. Why: three reviewers each defaulting to 8 workers is
  24 cores for one diff, and caps summing to 66 GB crashed WSL.
- One file has one writer per run. With two workers live on one repo the
  controller names who owns each file; a change inside another worker's
  file reaches you as verbatim text the controller hands you to paste, or
  waits for that worker's PR — never as your own edit. Why: two writers on
  one file is a conflict nobody owns.
- Commit working code as soon as it runs and before launching a long job,
  staging only your own files. Why: another agent may be committing to the
  same branch.

### Herdr configuration

- Worktree path: `[worktrees]` `directory = ".claude/worktrees"` in
  `~/.config/herdr/config.toml`, so a worktree opened through herdr lands at
  `<repo>/.claude/worktrees/<branch-slug>`, where `merge-cleanup` looks.
- `herdr-reviewr` is linked; the `herdr-push` plugin (`herdr.push`, feeds
  `herdr-remote`'s mobile approval relay) is installed pinned at `f4fdb06`
  (2026-09-13, #726) but inert: it exits unless `HERDR_RELAY` is set in its
  `.env`, and no relay is stood up. Reinstalling or updating it needs my own
  hands (`--ref <sha> --yes`), since the auto-mode classifier denies it as
  untrusted code integration.
- **The herdr `claude` integration stays installed** (`herdr integration
  status` shows `claude: current`). Screen detection gives idle/working/blocked
  for free, but not the session id: its SessionStart hook
  (`~/.claude/hooks/herdr-agent-state.sh`) is what reports each pane's Claude
  sessionId as `agent_session.value`, and `merge-cleanup`'s live-session guard
  matches a worker's own session against that value — without it, cleanup
  refuses an idle worker (#745). Never uninstall it; if a herdr update drops
  it, `herdr integration install claude` needs my own hands (the classifier
  denies it as self-modification). Ruled 2026-09-13, #725.
- **herdr's host is Zed's integrated terminal** (Windows Zed over its WSL
  remote, ruled 2026-09-17), in the same window as the file viewer
  (`zed <path>:<line>`, see `VISUAL-INSPECTION.md`). It needs no custom
  bindings: prefix keys, sidebar clicks, Shift+Enter, Wispr Flow dictation
  and Ctrl+V image paste into Claude Code were all checked working on Zed
  1.20.2. Image paste needs a live `WSL_INTEROP` in the Claude process itself:
  `wsl-interop-repoint.sh` fixes shells, Bash tool calls and each `claude`
  launch from a pane shell, not a Claude already running on a dead socket,
  whose clipboard then reads empty.
  The fix that needs no restart is in `VISUAL-INSPECTION.md` § Getting a
  pasted image to an agent as a file; until it is applied the controller
  reads the clipboard. herdr takes one client at a time — attaching from
  another terminal drops the current one; the server and panes keep
  running, so re-running `herdr` is the whole recovery.
- **Zed's terminal attaches herdr by itself.** The hook is in `~/.bashrc`,
  right after the `herdr()` wrapper: `ZED_TERM` is set only in a Zed
  terminal, so an interactive login shell there runs `herdr && exit`. It is
  guarded on `HERDR_PANE_ID` (unset only outside a herdr pane -- without it
  the shells herdr starts in its own panes re-attach forever), on `$-`
  containing `i` (never an agent Bash tool), and on `HERDR_NO_AUTOATTACH=1`,
  which gets you a plain shell in Zed when you want one. `herdr && exit`
  rather than `exec`, so a failed attach leaves the error on a live shell.
  Only the first terminal attaches: with a client already attached
  (`pgrep -u "$USER" -fx herdr`), a new Zed terminal stays a plain shell, and
  typing `herdr` there takes over. Why: a bare `herdr` kills the attached
  client, so every new terminal replaced the old one and Zed seemed unable to
  open a second (Chris, 2026-11-03).
  Zed's own `terminal.shell` setting is **not** the mechanism: it is ignored
  over the WSL remote, both in the Windows `settings.json` and in a project
  `.zed/settings.json` (checked 2026-09-20 on Zed 1.20.2 -- terminals still
  came up `/bin/bash -l`). `~/.bashrc` is in no git repo; the backup from
  this change is `~/.bashrc.bak-20260920-001302`.
- **Toast clicks follow the host.** `[ui.toast] delivery = "system"` calls
  `~/.local/bin/notify-send`, a shim that raises a Windows toast whose click
  runs `herdrfocus:<pane>` → `herdr-focus.vbs` → `herdr-focus-pick.ps1`
  (raises the host window by owning process) → `herdr-focus-latest` (focuses
  the pane). The picker's host list is `Zed,wezterm-gui,WindowsTerminal,Code`,
  first match wins; a host missing from it means a click raises nothing.
  The five live in `flow/bin/`; `flow/bin/herdr-toast-install` (run from the
  primary checkout) links them into `~/.local/bin` and points the
  `herdrfocus` registry handler at `flow/bin`. Windows cannot follow a WSL
  symlink over `\\wsl.localhost`, so the `.vbs` and `.ps1` are addressed by
  their `flow/bin` path, never the `~/.local/bin` link. Test with
  `HERDR_TOAST_PANE=<pane id> notify-send "t" "b"` from a different
  workspace — a toast for the already-focused pane looks like a no-op.
- **Fallback host: WezTerm nightly**, installed and configured
  (`C:\Users\canef\.wezterm.lua`). There Wispr pastes with Ctrl+V, so
  `CTRL+v`, `SHIFT+Insert` and a bare right click are bound to
  `PasteFrom 'Clipboard'`, and image paste is Alt+V (forwards the raw
  Ctrl+V). VS Code's terminal is retired as a host: it stopped delivering
  sidebar clicks, cause never found. The WezTerm install route, the paste
  probe, and the VS Code Shift+Insert diagnosis (2026-09-14) are in
  `docs/research/herdr-host-terminal-and-editor.md`.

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
  escalates to me is its entry in `~/.agents/skills/GLOSSARY.md`.
- A subagent or teammate sends its final report with `SendMessage` to the
  agent that sent the brief, by that agent's name, as the last act of its
  turn — never to team-lead or main by default. If that agent has exited,
  send it to the controller, naming in the first line whose work it is and
  that the spawner was gone. Why: a report is never dropped because its
  addressee died.
- A teammate or subagent does its own reading and running and spawns no
  nested subagent; a task too large for one agent is reported as such and
  stopped. Why: a nested agent reports to the top-level session instead of
  its spawner, and the work is lost.
- Spawning a teammate I can enter, entering one, and handing it an image
  (save a file, message the path): `docs/research/2026-09-28-teammate-attach.md`.
- **The controller/worker pairing survives `/clear`** (#964). `/clear` wipes
  a session's context, not its process: the session's pid, and everything
  keyed to it, are still there afterward. `implement-dispatch` appends one
  record per worker it starts to `~/.claude/sessions/<pid>.workers.jsonl`,
  a sibling of that pid's own session registry file — `{agent, tickets,
  branch, workspace, repo, cleanup, chris_merges, dispatched_at,
  proc_start}`, `proc_start` being the controller session's own
  `/proc/<pid>/stat` starttime at dispatch time. A `SessionStart` hook,
  `controller-restore` (`flow/lane/src/bin/controller_restore.rs`, wired into
  `flow/claude/settings.json`'s `SessionStart` array), reads that file for
  the resuming session's own pid on every session start, `/clear` included,
  drops any record whose `proc_start` does not match the resuming session's
  own — pids are small and get reused, especially across a WSL restart, so a
  sidecar left behind by a dead controller must never restore into whatever
  unrelated session now holds that pid — asks `herdr agent list` which of
  the remaining workers' agents are still alive and `gh pr list --head
  <branch>` whether each has an open or merged PR, and prints one line per
  worker: `You control implement-143 (sudokupad-art-143, agent working): PR
  #152 open, not merged — follow implement/references/merge.md § The merge; cleanup:
  <line>`. Both queries share one 12s deadline (under the hook's own 15s
  timeout in `settings.json`), so a worker whose query never got its turn is
  printed `unchecked` rather than silently dropped or misread as `herdr`/`gh`
  having failed. It is read-only besides that record file — `append` and
  `merge-cleanup`'s own removal take the same exclusive file lock on the
  sidecar, so the two can never interleave and lose a record — never
  re-sends a brief, and re-arms nothing: the printed line is the whole
  recovery; act on it the same as any other worker report. A session that
  has dispatched nothing, or whose every record is stale, gets no worker
  lines. `merge-cleanup` removes a worker's record when it removes that
  worker's workspace, so a landed and cleaned-up branch has nothing left to
  restore.
- **A dead controller's workers can be adopted** (#1098). A controller
  whose process exits — not a `/clear` — leaves its workers with no one to
  report to and no one allowed to merge their PRs, and `controller-restore`
  restores only into the same process. On every session start it also
  prints one line per orphan: a record whose controller's pid is dead, or
  alive under another starttime (a reused pid), whose workspace still
  exists and sits strictly under the session's cwd, so a worker's own
  session is never offered itself — `Orphaned worker implement-345
  (twitch-rules-scroller-345): its controller, pid 7313, is gone — adopt it
  with: controller-adopt twitch-rules-scroller-345`. It prints only.
  `controller-adopt <agent>`, run from the primary checkout, moves that
  record into this session's own `<pid>.workers.jsonl` under its starttime,
  landing it there before removing the dead copy and holding one adoption
  lock (`~/.claude/sessions/.adopt.lock`) from its scan to its landing, so
  of two sessions adopting one worker exactly one wins, a crash mid-adopt
  leaves a duplicate the live copy outranks (never offered, never adopted)
  rather than a lost worker, and a later `/clear` here restores it like a
  dispatched worker. It refuses while the worker's controller is alive, when
  the workspace is gone, off the primary checkout, and — before moving
  anything — when `herdr agent list` cannot answer, since the name it
  re-points the worker at would then be a guess. A second run on a worker
  this session already adopted says so and succeeds. It prints `Your
  controller is now <name>` — this session's herdr agent name, else its
  session name — for you to `SendMessage` to the worker; that message
  replaces the brief's controller (`implement/SKILL.md` § Control). Then the
  worker is yours, merge included. A spec run has its own path, `runfile.py
  resume`.

## Wait

- The controller never polls a worker. Its wait is going idle: a worker's
  `SendMessage` wakes an idle controller as its next turn about a second
  after the send. While the controller is inside a tool call the message is
  held, unseen, until that call returns, so it never sits in a long tool
  call (an untimed `herdr agent wait`, a long sleep, a blocking
  `TaskOutput`) while workers are out. To hear when a session goes idle,
  send it `SendMessage` with `notify_when_idle: true`. Why: polling loops
  and "are you done?" messages cost turns and interrupt the worker; measured
  on the socket fan-in prototype (#778).
- A worker that stops without reporting must still wake the controller. Why:
  in the #781 trial two workers finished without reporting and the run
  stalled ~4 h unseen (#820). The controller subscribes to each worker it
  dispatches, and again after every message it sends one: `SendMessage` to
  the worker with `notify_when_idle: true` and no `message` key at all:
  `SendMessage({to: "<worker session name>", notify_when_idle: true})`, the
  name on the dispatch report's `send to (SendMessage):` line — never the
  herdr agent name on its `agent:` line, which `SendMessage` rejects. A
  `not registered yet` line means `ListAgents` shows the worker as
  `implement-<n>-…`; send to that name.
  Omit `message` rather than passing `""`: the tool's schema lists `message`
  under `required` but defaults it, so a call that leaves it out validates
  and routes, while an empty `message` fails as invalid. A worker that is
  already idle when you subscribe, such as one that ended its turn to wait
  on its own background job, fires the notice at once on that same finished
  turn. Read its pane once, and don't subscribe again until it sends you
  something: in spec-300 (2026-11-07) three re-subscriptions gave three
  identical notices. The idle notice reaches the controller only. On it, read that worker's pane
  (`herdr agent read <name>`) and say nothing to Chris unless the pane holds
  a question for him. The `Stop` hook `worker-stop-alert.sh` is registered:
  Chris retired it on 2026-10-04 because typing into the controller's pane
  landed in his own input, and re-registered it on 2026-11-17. Its alert is
  a peer message on the controller's inbox socket (#1946), never typed into
  a pane; `worker_alert_send_peer` in `hooks/worker-alert-lib.sh` holds the
  protocol. A missing record, key or socket is logged `not-sent` with its
  cause in `~/.claude/worker-stop-alerts.log`, with no fallback to typing.
  `sent` means the frame was written: the receiver replies with nothing, so
  a changed frame format or a rotated token also logs `sent`. Claude Code
  does not document the protocol
  (`docs/research/2026-11-21-peer-socket-auth-1946.md`). The false repeats
  are #1945. Under controller `drain` it sends nothing; it holds a heavy
  worker's stop once when nothing is running and no PR is open (#2220, its
  header states when). The send-time sibling `worker-send-alert.sh`
  (`PostToolUse` on `SendMessage`, #1540) is registered; its header states
  when it fires, and `worker-send-refuse.sh` (`PreToolUse` on `SendMessage`,
  #2050) refuses the bad send before it goes; its header states when.
- Dirty-stop guard (#1907): the registered `Stop` hook `worker-dirty-stop.sh`
  holds a worker's stop while its worktree has uncommitted files; its header
  states the contract.
- Long-running job: run it under `job-run --name <n> -- <cmd>` — output and
  exit survive a kill, and `job-run --status <n>` answers alive / finished /
  killed. `job-run` records the session that started it, and the `job-wake`
  mod (`flow/mods/job-wake/`) watches each run its own session started,
  however the command was spelled. When the Bash result carries a
  `job-wake: watching <n>` line, end the turn: the mod submits a prompt when
  the job ends, is killed or prints a failure line, naming the job, its
  `--status` line and the matched line. A run a subagent or teammate
  started with `job-run` in its own Bash command, or as a background call
  the hook wraps, wakes that agent by message (#1902). The lead gets the
  wake, naming the agent and why, when the agent is gone, failed, was
  killed, refuses the message or cannot be looked up. A `job-run` a script
  starts, or a spelling the mod does not read, names no agent, and its
  run wakes the lead as before (`LAUNCH` in
  `flow/mods/job-wake/hooks/register.ts`).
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
  (the `SIGNATURE` in `flow/mods/job-wake/hooks/register.ts`) and process exit, not only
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

- Status comes from the machine, never the terminal tail: `herdr agent get`,
  the sessions registry, HEAD, `ls-remote`, `gh pr list`. Detail:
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
`hooks/teach-merge.sh` can show them, on the first `gh pr view` or
`gh pr checks` of a session, to a session with no implement skill loaded.

## End

- The merge preconditions (§ Merge preconditions) are what a session with
  no skill loaded needs; the review loop, the merge and its `Closes` check
  are `implement/SKILL.md`'s alone.
- The controller follows every merge with
  `merge-cleanup --repo <primary checkout> <branch>`
  (`--help` for PR/URL, `--sweep` and `--reap`). The sweep shows its plan and asks
  before deleting; `--yes` answers for an unattended run. It removes the
  workspace, deletes the branch local and remote (the tip stays under
  `refs/deleted/<branch>`; `git branch <branch> refs/deleted/<branch>`
  restores it), closes the herdr workspace, and fast-forwards the primary
  checkout. Its live-session guard stops an idle worker's herdr agent itself
  and proceeds; a working or blocked agent, or a live session outside herdr,
  still refuses. Why: nothing else cleans up after a merge, worktrees pile
  up, and closing an idle worker's pane by hand was a chore Chris no longer
  does.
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
