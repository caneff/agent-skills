#!/usr/bin/env bash
# The pre-report gate: run from the worktree before reporting a sha.
# Fails unless the tree is clean, <sha> is an ancestor of <tip>, and, on an
# implement-<n> branch or a spec run's spec-<n>, the merge check (fix-check.sh)
# passes. The workspace's .scratch/ is not checked: merge-cleanup discards it.
# Usage: bash pre-report-gate.sh <sha> [<tip, default HEAD>]
# Exit 0 + a pass line to quote in the report; 1 + a one-line reason; 2 on
# usage or a sha git cannot resolve.
set -u

sha=${1:-}
tip=${2:-HEAD}
[ -n "$sha" ] || { echo "usage: pre-report-gate.sh <sha> [<tip, default HEAD>]" >&2; exit 2; }

git rev-parse --git-dir >/dev/null 2>&1 || { echo "pre-report gate: not a git repo" >&2; exit 2; }
sha=$(git rev-parse --verify --quiet "$sha^{commit}") ||
  { echo "pre-report gate: cannot resolve '${1}' to a commit" >&2; exit 2; }
tip_sha=$(git rev-parse --verify --quiet "$tip^{commit}") ||
  { echo "pre-report gate: cannot resolve '$tip' to a commit" >&2; exit 2; }

# A failed `git status` is not a clean tree: exit 2 with git's own words.
# git's stderr is kept apart so a warning on a successful run is no file name.
errs=$(mktemp) || { echo "pre-report gate: cannot make a temp file" >&2; exit 2; }
trap 'rm -f "$errs"' EXIT
dirty=$(git status --porcelain 2>"$errs") ||
  { echo "pre-report gate: git status failed: $(cat "$errs")" >&2; exit 2; }
if [ -n "$dirty" ]; then
  echo "pre-report gate: uncommitted or untracked files — commit or remove them:" >&2
  printf '%s\n' "$dirty" >&2
  exit 1
fi

top=$(git rev-parse --show-toplevel) || { echo "pre-report gate: cannot resolve the repo root" >&2; exit 2; }
scratch_status=".scratch/ clear"
if [ -d "$top/.scratch" ]; then
  if listing=$(ls -A "$top/.scratch" 2>&1); then
    [ -z "$listing" ] || scratch_status=".scratch/ left for merge-cleanup"
  else
    scratch_status=".scratch/ unreadable"
  fi
fi

if ! git merge-base --is-ancestor "$sha" "$tip_sha"; then
  echo "pre-report gate: ${sha:0:12} is not an ancestor of ${tip} (${tip_sha:0:12}) — an amend or a rebase destroyed it" >&2
  exit 1
fi

branch=$(git rev-parse --abbrev-ref HEAD 2>"$errs") ||
  { echo "pre-report gate: cannot read the branch name: $(cat "$errs")" >&2; exit 2; }
if [[ "$branch" =~ ^(implement|spec)-([0-9]+)$ ]]; then
  n=${BASH_REMATCH[2]}
  # Light tier never runs this gate.
  check=$(bash "$(dirname "${BASH_SOURCE[0]}")/fix-check.sh" "$n" "$branch" 2>&1)
  rc=$?
  [ "$rc" -ne 1 ] || { echo "pre-report gate: $check" >&2; exit 1; }
  [ "$rc" -eq 0 ] || { echo "pre-report gate: fix-check.sh could not run (exit $rc): $check" >&2; exit 2; }
  dispositions_status="$check"
else
  dispositions_status="branch '$branch' is not implement-<n> or spec-<n>, dispositions not looked for"
fi

echo "pre-report gate: clean tree, ${scratch_status}, ${dispositions_status}, ${sha:0:12} is an ancestor of ${tip} (${tip_sha:0:12})"
