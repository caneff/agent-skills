# shellcheck shell=bash
# Sourced by block-dangerous-git.sh, never run: a worker's PR goes through
# implement/pr_tail.py (#3067), which refuses a body with no `Door:` line and
# runs its `gh` in a process this hook does not read. It reads the hook's
# COMMAND and the ownership lib's create_re, runs_gh and gh_dir.
# check_worker_pr either returns or exits 2.

# A worker's workspace: a linked worktree of either harness, or any checkout on
# an `implement-<n>` branch. WORKER_AT names what matched.
worker_checkout() { # <dir>
  local top branch
  top=$(git -C "$1" rev-parse --show-toplevel 2>/dev/null) || return 1
  case "$top/" in
    */.claude/worktrees/* | */.gemini/antigravity-cli/worktrees/*) WORKER_AT=$top; return 0 ;;
  esac
  branch=$(git -C "$1" branch --show-current 2>/dev/null)
  [[ "$branch" =~ ^implement-[0-9]+$ ]] || return 1
  WORKER_AT="branch $branch"
}
# Is the create a worker's: judged in the session's checkout and in the one gh
# runs in, so neither clears the other. 1 no, and 3, PR_WHY saying why, when the
# second cannot be told.
create_is_a_workers() {
  worker_checkout . && return 0
  gh_dir || return 3
  [ "$GH_DIR" != . ] && worker_checkout "$GH_DIR"
}
check_worker_pr() {
if runs_gh "$create_re"; then
  create_is_a_workers; rc=$?
  if [ "$rc" = 3 ]; then
    echo "BLOCKED: '$COMMAND' opens a PR, and this guard cannot tell where gh runs ($PR_WHY), so it could be a worker's. Run it from the checkout itself, or as 'cd <absolute path> && gh pr create ...' with a literal path and no other cd." >&2
    exit 2
  elif [ "$rc" = 0 ]; then
    echo "BLOCKED: '$COMMAND' opens a PR from a worker workspace ($WORKER_AT) without the Door check. Write the body file (implement/references/pr.md § The PR), then run: python3 ~/.agents/skills/implement/pr_tail.py --title \"<title>\" --ticket <n> [--ticket <m>...] [--body-file <path>]" >&2
    exit 2
  fi
fi
}
