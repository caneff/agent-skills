# Session recovery (read when a restart cut a session off)

- **A session a restart cut off is re-prompted** (#2901). herdr restores
  each pane with `claude --resume`, which leaves a session that was mid-turn
  idle. The `resume` `SessionStart` hook
  `flow/claude/hooks/restart_reprompt.py` sends that session one
  `herdr agent prompt` naming the restart time and the last tool call. Its
  header states the conditions. `~/.local/state/restart-reprompt/log` lists
  what it prompted and what it found cut off but could not prompt.
