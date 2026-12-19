# Can every worker be a subagent? Feasibility of removing the herdr pane path

Asked by Chris on 2026-12-13: drop the pane machinery entirely if subagents
can give what a pane gives. This note records what was checked that day. It
follows `2026-12-10-panel-ditching-trial.md`, whose two misses spec #2381's
verdict slice (#2397, bbafbdd5) has since fixed.

This note is also the standing reference on how subagent workers behave: a
section added later states its own fetch date and sources.

## What was read

Claude Code docs, fetched 2026-12-13 as raw page markdown, on Claude Code
2.1.346:

- sub-agents: `https://code.claude.com/docs/en/sub-agents.md`
- hooks: `https://code.claude.com/docs/en/hooks.md`
- agent view: `https://code.claude.com/docs/en/agent-view.md`

## What the docs say

- **Nesting.** "By default, a subagent can spawn subagents of its own, up to
  three layers below the main conversation." `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`
  changes the depth; `1` turns nesting off. A custom agent keeps the `Agent`
  tool only when its `tools` list names it.
- **Background jobs.** "A background subagent can leave a background Bash or
  PowerShell command running past the end of its turn. When that command
  ends, Claude Code sends the subagent a notification."
- **Resume.** "Subagent transcripts persist within their session. You can
  resume a subagent after restarting Claude Code by resuming the same
  session." The resume is a `SendMessage` to the agent id or name. A name
  given before the session's last compaction does not survive the restart;
  the agent id does, and is on disk at
  `~/.claude/projects/<project>/<sessionId>/subagents/agent-<agentId>.meta.json`.
  Transcripts are deleted after `cleanupPeriodDays`.
- **Agent view.** `disableAgentView: true` turns off background agents and
  agent view, and with it the exit dialog's "Move to background and exit".
- **Hook input.** A `PreToolUse` event fired inside a subagent carries
  `agent_id` and `agent_type`. `SubagentStart` and `SubagentStop` exist;
  `SubagentStop` carries `agent_transcript_path` and
  `last_assistant_message`, and `decision: "block"` keeps the subagent
  running.
- **Typing to a worker.** "While that subagent's row is still in the subagent
  panel, type into its transcript to resume it yourself."
- **Count.** "By default, at least 20 subagents can run at once in a
  session"; `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` changes it.

The docs leave one point open: a background subagent gets a reduced built-in
tool set, and they do not say whether `Agent` is in it.

## A hook's cwd

Claude Code docs, fetched 2026-12-14 as raw page markdown, on Claude Code
2.1.346: hooks and sub-agents as above, and
`https://code.claude.com/docs/en/worktrees.md` (the desktop-app case).

- **`cwd` in hook input** is the "Current working directory when the hook is
  invoked". It "follows Claude": "the worktree root after Claude enters a
  worktree, and the new directory after Claude runs `cd`."
- **`CLAUDE_PROJECT_DIR`** is "the directory the session started in, which is
  the worktree when you start with the `--worktree` flag". Entering a worktree
  mid-session does not move it. A desktop-app worktree session is the
  exception: it points at the main checkout.
- **In a subagent.** It starts in the main conversation's working directory;
  "`cd` commands don't persist between Bash or PowerShell tool calls and don't
  affect the main conversation's working directory". With `isolation:
  worktree` its commands run inside its worktree.
- **Starting directory.** `SubagentStart` input carries the common fields
  (`cwd` among them), `agent_id` and `agent_type`; it has no separate field
  for the subagent's starting directory.

The docs do not state: what `cwd` a hook gets for a tool call inside a
subagent, what `CLAUDE_PROJECT_DIR` is inside an `isolation: worktree`
subagent, or whether `PostToolUse` already shows a `cd` made by that same
call. None of the three was probed.

## The probe

One background subagent (`general-purpose`, haiku, `isolation: "worktree"`),
started from a controller session in the agent-skills primary checkout:

- It ran in `.claude/worktrees/agent-<id>` on branch `worktree-agent-<id>`.
- It had the `Agent` tool, started one nested subagent (haiku, `Explore`) and
  got its reply back.
- It started `sleep 15; echo PROBE-JOB-DONE` with `run_in_background`, ended
  its turn, and was woken by the completion notice with the output.
- It had `SendMessage`, as a deferred tool it loaded with `ToolSearch`.

So a plain heavy ticket's worker, which runs three review subagents and waits
on its own suite run, can itself be a subagent.

## Not checked

- A box restart. The trial proved `kill -9` then `claude --resume` resumes
  each subagent by message; a WSL restart was not tried.
- Typing into a subagent's transcript from the panel.
- More than seven workers at once in one session.
- Two layers of nesting under a worker (a reviewer's own subagent).

## What still needs building

- **A host for drain's workers.** `drain` is a Python process under
  `job-run` and has no `Agent` tool. Its workers need a controller session.
- **A record of a plain worker's agent id.** A spec run keeps it in the run
  file's clump, which is how `name-slice-ask.py` names the asker and how
  `runfile.py resume` lists who to message. A plain ticket has no run file.

## Use so far

One spec run since #2381 landed used subagent slices: spec-2476 on
2026-12-12, 7 of 7 landed. The friction log records two of its workers
putting PRs up with one-line bodies, two send-backs.
