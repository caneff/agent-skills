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
- **~06:47 #1702 return: "PR up"**, PR #1734, head `86b05f1b`, 37 tool
  calls, about 6 min. It was not a question. Three things the worker flagged:
  - The pre-report gate failed in the worker because `branch.implement-1702.base`
    was unset: `implement-dispatch` records it at dispatch
    (`implement_dispatch.rs` test at line 2640), and the hand dispatch skipped
    it. The worktree sandbox refused the worker's own `git config` write to
    the shared config. **Trial finding: the subagent dispatch has to record
    the slice base itself.** The controller set it for 1701, 1702 and 1703.
  - `selector_check.py command --slice` printed the main-based Narrowed
    line, with no spec ref, so the worker ran AGENTS.md's slice line by
    hand. Not subagent-specific.
  - It ran the suite at `TESTS_JOBS=4` undeclared: the brief carried no
    `--run` id, so it could not write a job record. **Trial finding: the
    slice prompt should carry the run id.**
- **06:50 #1702 gate**: `PRE_REPORT_TREE_ONLY=1 pre-report-gate.sh HEAD` in
  its worktree: clean tree, exit 0. Merge checks: label `ready-for-agent`,
  base `spec-1687`, CLEAN, fix-check 0 (slice). Skip rule failed on
  `seam-section: differs` (the PR rewords the seam's "Blind to" line), so the
  controller reruns the slice line on the merge tree.
- **~06:52 #1703 and #1701 interim stops**: each ended its turn "waiting
  on its own background work" (its suite run). A job-wake alert fired at
  06:50 on a failing test in #1701's own run
  (`build-stream-rig.bat deploy removes the exe's source stamp before it
  builds`); the worker owns it, so the controller did nothing.
- **06:58 #1702 rerun green**: slice line on the merge tree, 4632 pass,
  0 fail (widened: `.audit-ignore.md` reached by no test), about 3.5 min.
- **06:59 #1702 merged** into `spec-1687` as `02734237`, base unchanged
  since the rerun. `runfile.py land` recorded it.
- **07:00 #1702 cleanup**: `merge-cleanup implement-1702` refused:
  `cannot remove a locked working tree, lock reason: claude agent
  agent-a8cbf76fd34332d0e (pid 2705204 ...)`. Claude Code locks each
  isolation worktree under the controller's own pid and keeps the lock after
  the subagent returns. The controller ran `git worktree unlock`, and the
  second run removed the worktree and both branches. **Trial finding:
  `merge-cleanup` has to unlock a returned subagent's worktree** (or the
  controller does it by hand, as here). #1702 stays open until the
  integration PR, as a slice should.
- **C3 start, pre-exit snapshot**: #1701 `implement-1701` at `91e26e92`,
  #1703 `implement-1703` at `5e914635`; both trees clean, neither branch
  pushed yet. Both subagents are waiting on their own suite runs.
  "CANARY 3 READY" sent.
- **~07:02 #1703 return: "PR up"**, PR #1735, head `5e914635`, 60 tool
  calls, about 12 min. Not a question. Pins verified byte-identical over 42
  PNGs; three mutations seen red. One advisory (`glob` via `standard`) left,
  since its fix needs `--force` and standard 12. Same two prompt gaps as
  #1702 (`selector_check --slice` printed the main line; no run id to
  declare a job).
- **07:03 #1703 gate**: tree-only gate clean; label `ready-for-agent`, base
  `spec-1687`, CLEAN, fix-check 0. Rerun owed: the base moved (#1702 landed
  after #1703 branched) and the seam section reads `differs` (#1702's
  AGENTS.md edit is on the base, not the head). Rerun started in the
  background. Chris had not yet started C3, so only #1701 is in flight
  besides the controller's own rerun.
- **06:53-06:54 #1701 suite red twice**: job-wake reported `seam-1701`
  exit 1 and `seam-1701b` failing the same test
  (`build-stream-rig.bat deploy removes the exe's source stamp before it
  builds`). The worker owns it; it has not asked anything.
- **~06:56 #1703 rerun green**: 4644 pass, 0 fail (widened:
  `docs/agents/lint.md` reached by no test). Base unchanged.
- **~06:56 #1703 merged** into `spec-1687` as `85f451e2`. Cleanup needed
  the same `git worktree unlock` first; it then discarded the worker's 91
  scratch files (old/new render comparison) as the dry run said.
- **06:57 #1704 dispatched**: the frontier reads it `slice` now that #1703
  landed. Closures re-resolved on `spec-1687` at `85f451e2`;
  `loop.py dispatch --free 2` picked #1704. The controller recorded
  `branch.implement-1704.base` before dispatch this time. Registered.
- **C3 restart snapshot (06:57)**: #1701 `implement-1701` at `9fd38350`,
  #1704 `implement-1704` at `85f451e2` (just started); both trees clean.
  "CANARY 3 READY" sent again.
- **07:00-07:05 #1701 suite green** on its third and fourth runs.
- **~07:06 #1704 interim stop**: waiting on its own suite run.
- **~07:07 #1701 return: "PR up"**, PR #1736, head `35b6eb76`, 135 tool
  calls, about 25 min. Not a question. It merged `origin/spec-1687` in (a
  conflict in `layout/layout.art-names.test.mjs`, kept both imports) and
  fixed a new collection-name literal that #1702 brought into `deploy.mjs`:
  the `deploy.mjs` collision the 06:40 hold predicted, absorbed by the
  worker, not a controller step. No `Seam run at:` line (its last green run
  started before its last push), so the controller's rerun is owed
  regardless. Two ruled-by-worker readings: `rmdirSync` now called zero
  times in `e2e/scenarios.mjs` (the AC said "once"), and comment-audit "A3"
  read as 15 comments in two report groups.
- **07:08 #1701 gate**: tree-only gate clean; label `ready-for-agent`, base
  `spec-1687`, CLEAN, fix-check 0, base in head. Rerun started.
  C3 not yet run by Chris; from here only #1704 is in flight.
- **~07:08 #1704 return: "PR up"**, PR #1737, head `5a7d73fb`, 55 tool
  calls, about 10 min. Not a question. Adds eslint 10.16.0 and neostandard
  0.14.2 (pinned), removes standard; the spec's C2 ruling covers the swap.
  Rule differences listed in the PR body and `docs/agents/lint.md`. The
  worker ran the main-based narrowed line (`origin/main`), which widened to
  the full suite: 4645 pass, 0 fail. Its `live-switch-gate.mjs` printed
  "skipped, a branch is checked out" rather than exit 75.
- **07:09 #1704 gate**: tree-only gate clean; label `ready-for-agent`, base
  `spec-1687`, CLEAN, fix-check 0. Its merge waits on #1736's, then gets
  its own rerun on the merge tree.
- **No slice in flight from here.** Chris did not start C3 while two (or
  one) slices ran: the window closed at 07:08.
- **~07:13 #1701 rerun green**: 4652 pass, 0 fail (widened:
  `build-stream-rig.bat` is not a script or doc). Base unchanged.
- **~07:14 #1701 merged** into `spec-1687` as `6156ffd0`; unlock, then
  `merge-cleanup` clean. #1737's rerun on the new merge tree started.
- **~07:20 #1737 rerun green** on the merge tree with #1701 in: 4653 pass,
  0 fail (widened: `docs/agents/lint.md` reached by no test). Base unchanged.
- **~07:21 #1704 merged** into `spec-1687` as `f1ef7003`; unlock, then
  `merge-cleanup` clean. **Run stops here**, as scoped: no integration PR.
  `spec-1687` tip `f1ef7003` holds the four slices on `b00444b7`; all four
  tickets stay open for the integration PR. `npm audit --package-lock-only`
  on the tip: 0 vulnerabilities (#1704's removal of `standard` cleared the
  `glob` advisory #1703 left).

## Canary results

- C1 (ask gate): **the prompt surfaced in the controller tab; the deny path
  is untested.** Chris (07:30): he got a permission prompt in this tab during
  the run and approved it; he does not remember what it named.
  `taskkill*obs64*` is an `ask` rule in `~/.claude/settings.json`, which
  outranks auto mode, and the canary's one tool call took 326 s: the prompt
  was almost certainly the canary's, held until Chris answered. So a
  background subagent's ask does reach the tab and waits rather than being
  auto-denied. Not shown: whether it named the subagent, and whether Esc
  denies the call and leaves the subagent running.
- C3 (controller death): **not run.** "CANARY 3 READY" went out at 06:52
  (two slices in flight) and 06:57 (#1701 and #1704); Chris had not started
  it when the last slice returned at 07:08. No evidence either way on
  survival of a dead or backgrounded controller.
- C4 (sidebar dot): **not observed.** Chris (07:30) does not remember
  what the dot showed.

## Findings from the run itself

1. **Every slice landed green**, four of four, with no question asked and no
   Chris intervention. Each return arrived as a hand-back message plus a
   task notification; reporting through the return value worked.
2. **Subagent dispatch skips `branch.implement-<n>.base`.** `implement-dispatch`
   records it; the worktree sandbox refuses the worker's own write to the
   shared git config. Without it the pre-report gate and fix-check read the
   slice as an ordinary ticket. A subagent dispatcher must set it.
3. **Claude Code locks each isolation worktree under the controller's pid**
   and keeps the lock after the subagent returns. `merge-cleanup` refuses
   it; `git worktree unlock` first was needed four times out of four.
4. **The slice prompt carries no run id**, so no worker could declare its
   parallel suite run (each ran at 2-4 cores undeclared).
5. **`selector_check.py command --slice --base origin/spec-1687` printed the
   main-based line** for every worker; three ran AGENTS.md's slice line by
   hand, one ran the main line. Not subagent-specific.
6. **Interim "waiting on its own background work" notifications** arrive
   whenever a subagent ends its turn under a background job, and job-wake
   also forwards the subagents' own job results to the controller tab. That
   is noise for the controller: 10 or so wakes that needed no action.
7. The `deploy.mjs` hold that `loop.py dispatch` predicted was real but
   cheap: #1701's worker absorbed it when it merged `spec-1687` in.

## Verdict

**No go yet, because the trial is incomplete, not because anything failed.**
The slice path itself passed: four slices landed green, no work was lost,
no ask was lost, and Chris intervened zero times. But the three canaries
that carry the go criteria did not produce evidence: C1 showed the ask reaching the tab and
waiting, but was approved rather than denied, and nobody recorded whether it
named the subagent,
C3 was not run, and C4 was not observed. A go needs a second run on a spec
with at least two slices in flight for C3 and C4, and a C1 whose prompt Chris
reads (subagent named or not) and denies with Esc. Chris ruled (07:30) a
second trial goes ahead. Findings 2-4 are the code changes a
subagent dispatcher would need either way.

## Trial 2: canaries on throwaway subagents (Chris ruled "y", 10:32)

No spec in any Node repo had two clear slices (`frontier.py` over the active
repos: #1684 and #1685 one each), so C1, C3 and C4 run on throwaway
subagents. The slice path is already covered above.

- **10:32 dispatch**: heartbeat A and heartbeat B (sonnet, isolation
  worktree, background), branches `canary-hb-a` and `canary-hb-b` off
  `b00444b7`, never pushed. Each does 25 steps of a 45 s CPU workload and
  a commit to `canary-hb.txt`, one tool call each, and resumes from its last
  commit if interrupted. A commit's timestamp shows when the subagent was
  alive. The C1 rerun subagent (sonnet, no isolation) runs
  `taskkill.exe /IM obs64-canary-none.exe` (an `ask` rule), then `date -Is`.
- **10:33 C1 rerun returned**: `taskkill.exe` was denied ("the permission
  check rejected the tool call"), and the subagent went on to run
  `date -Is` at 10:33:12, about 25 s after dispatch. So a denied call
  leaves the subagent running. Open: whether Chris pressed Esc on a prompt
  in the tab, or the call was denied with no prompt (auto-denied). The
  latter would be a no-go signal.
- **10:35 C1 from Chris**: he got the prompt in this tab and pressed Esc.
  So the ask surfaced in the controller tab, Esc denied the one call, and the
  subagent kept running (its `date -Is` ran after). Whether the prompt named
  the subagent was not reported.
- **10:35 C4 from Chris**: the tab's dot read **yellow** with both
  heartbeats running and the controller idle. herdr's docs and config do not
  map colours to states, so a 3-minute probe records `herdr agent list`'s
  status for this tab's panes every 10 s while the controller sits idle.
- Heartbeats: both committed step 1 at 10:33:34.
- **10:34 C1 third run ("Canary C1 name check")**: Chris read the prompt
  in this tab before pressing Esc: **it named no subagent.** This misses
  the go criterion "C1 prompts in this tab naming the subagent", and
  contradicts sub-agents.md as § 7 quoted it ("names the subagent"). The
  cost: with several slices running, Chris cannot tell from the prompt
  which slice asks. Here, the command text was the only clue.
  Esc denied the call ("Permission for this tool use was denied") and the
  subagent ran `date -Is` after it, at 10:34:37: the deny leaves it running.
- **10:34-10:37 C4 probe** (`herdr agent list` every 10 s, controller pane
  `wC:p8`): `working` in 17 of 18 samples and `blocked` once, at 10:34:32,
  while the third C1 prompt was up. No `idle` sample while the heartbeats
  ran. The window mixes controller turns with idle stretches waiting on
  Chris, and the samples do not say which was which, so this does not
  isolate "controller idle, only subagents working". With Chris's yellow
  reading at 10:35 (taken while the controller waited on him), the best
  reading is: the dot shows working (yellow) while subagents run, and
  blocked while a subagent's ask is up.
- Heartbeats: both at step 5, 10:36:42. C3 starts now.
- **~10:38 C3 step 1, "Move to background and exit" (Chris confirmed the
  option), then reattach with
  `claude agents`.** Both heartbeats stopped at step 7 (committed
  10:38:17); step 8 never came. On reattach the harness reported both
  "didn't finish before the previous session ended ... in-process state was
  lost". Work committed before the exit was all there: 7 commits each,
  clean trees, worktrees still locked under the old pid.
  - The reattached conversation runs under a **new session id**
    (`a77e27d6`, old `e0bce5db`) in a `claude bg-spare` process under
    `bg-pty-host` and `claude daemon run`. The subagent transcripts stayed
    under the old id, so `SendMessage` to either agent id failed: "No
    transcript found". **Neither subagent kept running and neither could be
    resumed: both need a manual re-run.** For a slice that means a new
    worker in the old worktree, whose prompt has to say where to pick up.
  - 10:39 both re-dispatched by hand (new agent ids, no isolation, told to
    `cd` into their old worktrees and continue from their last commit).
- **10:40:25** both re-run heartbeats committed step 8: the manual re-run works. Next: `kill -9 267743` (the `bg-spare` host) and `claude --resume`.
- **~10:41 C3 step 2, `kill -9 267743` then `claude --resume`.** Both
  re-run heartbeats stopped at step 9 (10:41:12), trees clean. On resume the
  harness said their transcripts were saved and they could be resumed by
  message; the **session id stayed `a77e27d6`**. `SendMessage` to each
  agent id answered "Resuming agent" for both. A background check waits
  for each heartbeat's next commit to prove it really runs again.
- **10:54 heartbeat A finished**: 25 commits past `b00444b7`, no step
  twice, clean tree. After the resume it committed step 10 at 10:42:30,
  about 45 s after the message, and ran on to step 25. **`kill -9` and
  `claude --resume` lost no committed work and resumed the subagent by
  message** (it lost only the step in progress).
- **10:54 heartbeat B finished** the same way: 25 commits, step 10 at
  10:42:30, no step twice, clean tree, nothing pushed. Both canary worktrees
  removed; branches `canary-hb-a` and `canary-hb-b` are local only, and the
  force delete they need is left to Chris by the git guard.

## Verdict after trial 2

**No-go on the stated criteria, on two counts; everything else passed.**

| Criterion | Result |
|---|---|
| Every slice lands with its gate green | Pass: four of four (trial 1) |
| C1: ask prompts in the tab, naming the subagent | **Miss**: prompts in the tab, Esc denies one call, the subagent keeps running; but the prompt names no subagent |
| C3: controller death loses no work | **Split**: `kill -9` then `claude --resume` keeps the session id, and `SendMessage` resumes each subagent from its transcript, losing only the step in flight. "Move to background and exit" stops every subagent, moves the conversation to a new session id, and leaves no transcript to resume: each needs a manual re-run. Committed and on-disk work survived both. |
| C4: sidebar shows working | Pass: yellow, `working` in herdr, `blocked` while an ask is up |
| Chris intervenes no more than a pane run | Pass: no slice needed him (trial 1) |

The two misses, and what each would take:

1. **Unnamed asks.** With three slices out, Chris cannot tell from the prompt
   which slice is asking. A pane per worker answers that by where the prompt
   appears. A go would need a harness that names the subagent in the prompt,
   or a rule that a slice names itself in the command it asks on.
2. **Background-and-exit kills the slices.** § 7 expected agent view's
   supervisor to recover a dead controller. It does not: the move itself ends
   every subagent unresumably. A crash and `--resume` recovers. So a
   subagent controller must never be backgrounded with slices in flight,
   a rule a person has to remember at exit time. Today's panes survive both.

Findings 2-4 from trial 1 (slice base, worktree lock, run id) stand as the
code a subagent dispatcher would need whatever the verdict.
