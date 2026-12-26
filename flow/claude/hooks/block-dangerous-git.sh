#!/bin/bash
# Git guardrails (PreToolUse, Bash): the rules and what each refuses are in
# git_guard.py's docstring. This shim only runs it and turns any failure of it
# into a refusal: a crash, a missing file or a broken python3 must never read as
# "allowed". The guard exits 3 for a block; the hook exits 2.
here="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
input=$(cat)
err=$(printf '%s' "$input" | python3 -I "$here/git_guard.py" 2>&1 >/dev/null); rc=$?
[ "$rc" = 0 ] && exit 0
[ "$rc" = 3 ] && { printf '%s\n' "$err" >&2; exit 2; }
echo "BLOCKED: could not scan the command (python3 $here/git_guard.py exited $rc): ${err##*$'\n'}" >&2
exit 2
