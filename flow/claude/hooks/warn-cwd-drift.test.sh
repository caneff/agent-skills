#!/usr/bin/env bash
# Contract test for warn-cwd-drift.sh: a PostToolUse Bash event whose cwd is
# where the call left the session, CLAUDE_PROJECT_DIR where it started -> the
# warning as additionalContext, or nothing. The hook never rules on the call:
# every case must exit 0.
# Run: bash flow/claude/hooks/warn-cwd-drift.test.sh
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
here=$(dirname "$(readlink -f "$0")")
hook="$here/warn-cwd-drift.sh"
tmp=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
# shellcheck source=../../../tests/fixture-identity.sh
. "$here/../../../tests/fixture-identity.sh"
fails=0

primary="$tmp/primary"
git init -q "$primary"
fixture_identity "$primary" "$tmp" || exit 1
git -C "$primary" commit -q --allow-empty -m seed
own="$primary/.claude/worktrees/implement-1"
other="$primary/.claude/worktrees/implement-2"
seam="$primary/.scratch/seam"
own_seam="$own/.scratch/seam"
for wt in "$own" "$other" "$seam" "$own_seam"; do git -C "$primary" worktree add -q --detach "$wt"; done
mkdir -p "$own/src" "$other/src" "$primary/.scratch/notes" "$tmp/loose/.scratch/x"
ln -s "$own" "$tmp/own-link"
ln -s "$tmp/loose" "$tmp/loose-link"
# What a removed worktree leaves behind: a plain directory, and one whose .git
# points at a gitdir that is gone.
leftover="$primary/.claude/worktrees/leftover"
pruned="$primary/.claude/worktrees/pruned"
mkdir -p "$leftover" "$pruned"
echo "gitdir: $tmp/no-such-gitdir" > "$pruned/.git"

# answer <start dir> <cwd> [agent id] -> the hook's stdout; a non-zero exit fails.
# An empty <start dir> leaves CLAUDE_PROJECT_DIR unset.
answer() {
  local out rc start=()
  [ -n "$1" ] && start=("CLAUDE_PROJECT_DIR=$1")
  jq -n --arg c "$2" --arg a "${3:-}" \
    '{hook_event_name:"PostToolUse",tool_name:"Bash",cwd:$c} + (if $a == "" then {} else {agent_id:$a} end)' > "$tmp/in.json"
  out=$(env -u CLAUDE_PROJECT_DIR "${start[@]}" bash "$hook" < "$tmp/in.json" 2>"$tmp/err"); rc=$?
  [ "$rc" = 0 ] || { echo "FAIL: hook exited $rc: $(cat "$tmp/err")" >&2; : > "$tmp/failed"; }
  printf '%s' "$out"
}
warns() { # <name> <start> <cwd>
  local got got_text want
  got=$(answer "$2" "$3")
  got_text=$(printf '%s' "$got" | jq -r 'select(.hookSpecificOutput.hookEventName == "PostToolUse") | .hookSpecificOutput.additionalContext')
  want="warn-cwd-drift: that call left the session's cwd in $3, which is not part of the session's own checkout (the session started in $2). Relative paths now resolve there; cd back or use absolute paths."
  if [ "$got_text" != "$want" ]; then echo "FAIL: $1 — want '$want', got: ${got:0:600}"; fails=1
  elif printf '%s' "$got" | jq -e 'has("decision") or (.hookSpecificOutput | has("permissionDecision"))' >/dev/null; then
    echo "FAIL: $1 — the hook ruled on the call: $got"; fails=1
  else echo "PASS: $1"; fi
}
silent() { # <name> <start> <cwd> [agent id]
  local got
  got=$(answer "$2" "$3" "${4:-}")
  if [ -n "$got" ]; then echo "FAIL: $1 — want nothing, got: ${got:0:600}"; fails=1; else echo "PASS: $1"; fi
}

warns "another session's worktree warns" "$own" "$other"
warns "a directory inside another worktree warns" "$own" "$other/src"
warns "the primary session in a worktree warns" "$primary" "$other"
warns "a seam checkout under the primary's .scratch warns" "$primary" "$seam"
warns "a seam checkout under the session's own .scratch warns" "$own" "$own_seam"
warns "a .scratch directory outside the session's checkout warns" "$own" "$tmp/loose/.scratch/x"
warns "a leftover directory under the own .claude/worktrees warns" "$primary" "$leftover"
warns "a pruned worktree under the own .claude/worktrees warns" "$primary" "$pruned"

silent "the session's own worktree is silent" "$own" "$own"
silent "a directory inside the own worktree is silent" "$own" "$own/src"
silent "a session started below its worktree root is silent at the root" "$own/src" "$own"
silent "the own worktree reached by a symlink is silent" "$tmp/own-link" "$own"
silent "the primary checkout is silent" "$primary" "$primary"
silent "a worktree session back in the primary checkout is silent" "$own" "$primary"
silent "a plain .scratch directory in the own checkout is silent" "$primary" "$primary/.scratch/notes"
silent "a start directory that is no checkout is silent below itself" "$tmp/loose" "$tmp/loose/.scratch/x"
silent "a start directory that is no checkout, reached by a symlink, is silent" "$tmp/loose-link" "$tmp/loose/.scratch/x"
silent "a subagent's call is silent" "$primary" "$other" agent-abc
silent "no start directory is silent" "" "$other"
silent "a start directory that is gone is silent" "$tmp/gone" "$other"
silent "a cwd that is gone is silent" "$own" "$primary/.claude/worktrees/gone"
silent "an event with no cwd is silent" "$own" ""

garbage=$(CLAUDE_PROJECT_DIR="$own" bash "$hook" <<<'not json' 2>"$tmp/err"); rc=$?
if [ "$rc" = 0 ] && [ -z "$garbage" ]; then echo "PASS: an unreadable event is silent and exits 0"
else echo "FAIL: an unreadable event — rc=$rc out=$garbage err=$(cat "$tmp/err")"; fails=1; fi

registered=$(jq -r '.hooks.PostToolUse[] | select(.matcher == "Bash") | .hooks[].command' "$here/../settings.json")
if [[ "$registered" == *"/flow/claude/hooks/warn-cwd-drift.sh"* ]]; then echo "PASS: settings.json registers it on Bash"
else echo "FAIL: settings.json has no PostToolUse Bash entry for warn-cwd-drift.sh"; fails=1; fi

[ -e "$tmp/failed" ] && fails=1
exit $fails
