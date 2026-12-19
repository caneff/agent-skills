# A slice run as a subagent

`implement-spec/SKILL.md` § The loop step 8: these lines change that step
for every slice of a spec with more than one.

**A slice runs as a subagent** (#2381), inside this session and with no
pane. That step's pane path is the fallback: a one-slice spec's slice (it has
no integration branch, so `--subagent` refuses it), and a slice whose
subagent path fails. The prep has already claimed that slice, and
`implement-dispatch` refuses a claimed ticket, so release the claim before
the pane dispatch: `gh issue edit <n> --repo <owner/name> --remove-label
in-progress --add-label ready-for-agent --remove-assignee @me` (a
`ready-for-human` slice kept its own label at the claim: leave out
`--add-label`). For every other slice, step 8's lines change like this:

- **Prep.** `loop.py dispatch --start subagent` runs each pick's
  `implement-dispatch --subagent`. That claims the clump, records the slice
  base and prints the slice prompt (under `worker prompt:`); it starts
  nothing.
- **Start.** Make the `Agent` call with `isolation: "worktree"` and
  `run_in_background: true`, passing the model the prep's first line names
  and, as the prompt, the line under `worker prompt:` verbatim.
- **Register.** Run `runfile.py clump <run-id> --tickets <tickets> --agent
  <agent id>`, one Bash call for every `Agent` call of the tick. It finds the
  worktree (`.claude/worktrees/agent-<agent id>`) itself.
- **Return.** Every return, a question or a "PR up", first gets the
  clean-tree check, run in the slice worktree, since a `Stop` hook does not
  fire for a subagent: `cd <that worktree> &&
  PRE_REPORT_TREE_ONLY=1 bash ~/.agents/skills/implement/pre-report-gate.sh
  HEAD`.
  Answers, findings and refusals (with the gate's own lines) reach it by
  `SendMessage` to its agent id, which resumes it. So does a stray report
  from a nested subagent the slice started
  (`implement/references/controller-variants.md` § Controller variants).
- **Merge and clean up.** Merge by `implement/references/merge.md`.
  Its slice substitutions apply. A returned subagent is already stopped, so
  step 4 waits for no idle notice, and `loop.py tail`
  (`merge-tail.md` § A slice's tail in one call) is its steps 4 and 5.
  A `--chris-merges` slice's `tail` runs once its PR reads merged (the one
  exception, `implement/references/merge.md` § The merge); `tail` passes
  `--unlock-agent <agent id>` to `merge-cleanup`, since Claude Code leaves the
  worktree locked and the flag lifts only that agent's lock.
- **Resume after a crash or exit.** `claude --resume` the same session,
  then `runfile.py resume <run-id>`: it lists the subagent clumps apart,
  with their agent ids, and `SendMessage` to each one continues it from its
  last commit. They get no re-announce line. One that `SendMessage` cannot
  reach is reconciled as a vanished worker
  (`implement-spec/references/rulings.md` § Parking and escalation).
