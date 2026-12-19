# Controller recovery (read when a controller was cleared or died)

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
- **A session a restart cut off is re-prompted** (#2901). herdr restores
  each pane with `claude --resume`, which leaves a session that was mid-turn
  idle. The `resume` `SessionStart` hook
  `flow/claude/hooks/restart_reprompt.py` sends that session one
  `herdr agent prompt` naming the restart time and the last tool call. Its
  header states the conditions. `~/.local/state/restart-reprompt/log` lists
  what it prompted and what it found cut off but could not prompt.
