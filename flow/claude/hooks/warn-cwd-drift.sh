#!/usr/bin/env bash
# PostToolUse(Bash) hook: warn when a call left the session's cwd inside a
# worktree (`.claude/worktrees/`) or scratch checkout (`.scratch/`) that is
# not the session's own (#1626). A `cd` there carries to the next call, whose
# relative paths then miss. It warns and never acts: no cd, no permission
# decision, always exit 0.
#
# The session's own worktree is the git checkout holding CLAUDE_PROJECT_DIR,
# the directory Claude Code says the session started in; `cwd` in the event is
# where the call left it. Checkouts are compared, not path prefixes: a seam
# checkout under the own `.scratch/` is another checkout and warns. A session
# that moved by EnterWorktree still started elsewhere, so it is warned.
#
# A cwd or session root the hook cannot read (no jq, an event that is not
# JSON, CLAUDE_PROJECT_DIR unset, either directory gone) produces no warning
# and exit 0: a missed warning is traded for an unbroken session.
#
# A subagent's call (it carries `agent_id`) is silent: its `cd` does not carry
# to its next call, and CLAUDE_PROJECT_DIR is its parent's, so an isolated
# subagent would be warned about its own worktree.

set -u
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR

command -v jq >/dev/null 2>&1 || exit 0
event=$(cat)
cwd=$(jq -r 'if .agent_id then "" else .cwd // "" end' <<<"$event" 2>/dev/null) || exit 0
start=${CLAUDE_PROJECT_DIR:-}
[ -n "$cwd" ] && [ -n "$start" ] || exit 0
here=$(cd "$cwd" 2>/dev/null && pwd -P) || exit 0
own=$(cd "$start" 2>/dev/null && pwd -P) || exit 0

case "$here/" in
  */.claude/worktrees/* | */.scratch/*) ;;
  *) exit 0 ;;
esac

own_top=$(git -C "$own" rev-parse --show-toplevel 2>/dev/null) || own_top=$own
# Nothing under the own checkout's .claude/worktrees/ is part of it, whatever
# git says there: a removed worktree's leftover directory resolves to the
# checkout around it.
case "$here/" in
  "$own_top"/.claude/worktrees/*) ;;
  *)
    if here_top=$(git -C "$here" rev-parse --show-toplevel 2>/dev/null); then
      [ "$here_top" != "$own_top" ] || exit 0
    else
      case "$here/" in "$own_top"/*) exit 0 ;; esac
    fi ;;
esac

jq -n --arg c "warn-cwd-drift: that call left the session's cwd in $cwd, which is not part of the session's own checkout (the session started in $start). Relative paths now resolve there; cd back or use absolute paths." \
  '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $c}}'
exit 0
