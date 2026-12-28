#!/usr/bin/env bash

set -u

# Follow a symlink to the hook first: repo_root is three levels up from the
# real flow/claude/hooks.
hook_path="$(readlink -f "$0")"
repo_root="$(cd "$(dirname "$hook_path")/../../.." && pwd)"

cmd="$(jq -r '.tool_input.command // ""' 2>/dev/null)"

# command-scan-lib.sh's `push_re`, so `git stash push` and `pushd` start no
# regeneration. Without command-scan-lib.sh, any `push` counts.
# shellcheck source=command-scan-lib.sh
if . "$(dirname "$hook_path")/command-scan-lib.sh" 2>/dev/null; then
  [[ "$cmd" =~ $push_re ]] || exit 0
else
  case "$cmd" in
    *push*) ;;
    *) exit 0 ;;
  esac
fi

log="$HOME/.claude/refresh-landed.log"
mkdir -p "${log%/*}" 2>/dev/null
python3 "$repo_root/landed/generate.py" >/dev/null 2>>"$log" &

exit 0
