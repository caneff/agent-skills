# The run file: one run's state, and what a resume reads

A run's state lives in **one JSON file per run**, at
`~/.cache/spec-run/<run-id>.json`, read and written by `implement-spec/runfile.py`.
`drain` keeps one per bundle, a session that dispatches `/implement` keeps its
own, and neither keeps state anywhere else.

```
python3 implement-spec/runfile.py start    <run-id> --repo <checkout> [--controller <agent>]
python3 implement-spec/runfile.py clump    <run-id> --tickets 901,902 --workspace <path> --agent <name> [--backend claude|agy] [--subagent-branch <name>]
python3 implement-spec/runfile.py job      <run-id> --clump 901 --cores 8 | --none | --done
python3 implement-spec/runfile.py land     <run-id> --clump 901 --sha <sha>
python3 implement-spec/runfile.py close    <run-id> --clump 901 --reason <text>
python3 implement-spec/runfile.py pr-up    <run-id> --clump 901 --pr 950 | --clear
python3 implement-spec/runfile.py waive    <run-id> --ticket 902 --hold open-blocker --reason <text>
python3 implement-spec/runfile.py show     <run-id>
python3 implement-spec/runfile.py resume   <run-id> --live a,b [--controller <agent>]
python3 implement-spec/runfile.py resume   [--repo <checkout>]
```

`resume` with no run id reads every run file of the repo (the cwd's, or
`--repo`) and lists each unsettled subagent worker with its agent id, tickets,
job, PR and run id: the workers to resume by `SendMessage` after a compaction or
`claude --resume`. A landed or closed clump and a pane worker are not listed,
and a run file it cannot read is named under `unreadable`, never skipped.

## What it holds

```json
{
  "run_id": "plain-901",
  "controller": "run-ctl-1a",
  "repo": "/home/c/src/x",
  "clumps": [
    {"tickets": [901, 902], "workspace": "/home/c/src/x/.claude/worktrees/agent-a1b2",
     "agent": "a1b2", "kind": "subagent", "backend": "claude",
     "job": {"state": "running", "cores": 8},
     "pr_up": null, "landed": null, "closed": null}
  ],
  "waivers": [
    {"ticket": 906, "hold": "open-blocker", "reason": "ruled: build it on the stub"}
  ]
}
```

- **The run id** names the file: letters, digits, dash, dot and underscore.
- **A clump's kind and backend** (`pane` or `subagent`; `claude` or `agy`,
  default `claude`). `clump` always records `subagent`: every worker is a
  background subagent, whatever its folder is called (#3260). `pane` survives
  only on a file written before kinds, which `load` reads back by folder name.
  On Claude, `--agent` is the agent id and `--workspace` its
  isolation worktree (`.claude/worktrees/agent-<id>`, found when left out);
  another agent's `agent-<id>` worktree is refused. With `--backend agy`, `--workspace` and
  `--subagent-branch <subagent-*>` are required: the initial branch `agy` made
  for its `Workspace: "share"` worktree, which `merge-cleanup` deletes.
- **A clump** is keyed by its **lowest ticket**, the number its branch is named
  for. Registering it again moves the workspace and the agent, keeps the landing
  sha and reopens a closed clump. It may grow and never drops a ticket, and a
  ticket in another clump is refused.
- **`landed`** is the clump's squash sha. A second, different sha is refused.
- **`closed`** is the one-line reason a clump finished with no landing of its
  own (#1310), such as a ticket found already fixed. Never record `main`'s tip
  as a landing instead: no command moves one to closed, and the way back is a
  hand edit of `landed` to `null` under `flock
  ~/.cache/spec-run/<run-id>.json.lock`, then `runfile.py close`.
- **`pr_up`** is the PR number of the worker's "PR up", or `null`. `--clear`
  resets it when findings go back to the worker, so a stop mid-fix reads as no
  PR up.
- **`job`** is the parallel job the worker has out: `running` with its cores,
  `done`, or `none`, which a new clump starts with. The worker writes it before
  it launches (`implement/SKILL.md` § Control), and while it reads `running` the
  `SubagentStop` hook lets the worker end its turn. `null` appears only in a
  file from before jobs existed.
- **A waiver** (#2364): [`rulings.md`](rulings.md) § Waiving a hold. A
  `shared-file` waiver from before #2357 loads and waives nothing.

Review findings are not here: they are in `dispositions-<n>.jsonl` in the review
cache (`implement/references/review.md` § Review), whose lines
`read_dispositions` refuses by file and line when one is malformed or repeats an
id.

## Why `~/.cache/spec-run/<run-id>.json`

A WSL restart wipes `/tmp` and a session scratchpad, and a restart is the event
this file exists for. One file per run, because a per-repo log left "which
tickets are out" to be read by eye (#781).

## Resume

`resume <run-id> --live <names>` splits one run's clumps: subagents to resume by
`SendMessage`, pane workers of an older file to `re-announce`, `vanished` ones,
and the landed and closed, which get no message. The live names come from the
machine, never from the file.

**A vanished worker** is one no message reaches. Read its workspace, decide
whether the work is there, and dispatch it again. `implement-dispatch` refuses a
ticket holding `in-progress` and an existing `implement-<n>` branch or
workspace, so first:

1. Move the kept branch and workspace aside, under a name not already taken
   (`git branch -m implement-<n> kept-implement-<n>`, then `git worktree unlock`
   and `git worktree move`: Claude Code leaves the worktree locked, and git
   refuses to move a locked one).
   Move a pushed `origin/implement-<n>` the same way and close any open PR from
   it.
2. Take `in-progress` off every ticket of the clump and put `ready-for-agent`
   back, except on a `ready-for-human` ticket, which loses `in-progress` only.
3. Dispatch, and record it with `clump` again.

## Writing

Every command that changes the file holds an advisory `flock` on
`<run-id>.json.lock` across its read-modify-replace, for up to 30 seconds
(`SPEC_RUN_RUNFILE_LOCK_TIMEOUT`), so two commands cannot overwrite each other's
change. Each write replaces the file in one step, so a reader sees the old file
or the new one. A write that fails leaves the previous state and exits non-zero
with one line on stderr, as every refusal does, a file this module does not
recognise included.

`SPEC_RUN_CACHE_DIR` moves the whole directory. An environment value that is not
a non-negative finite number is refused by name; an empty one means the default.
