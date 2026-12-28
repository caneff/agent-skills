#!/usr/bin/env bash
# PostToolUse(Bash) hook: after a `git push` to a repo's default branch,
# fast-forward that repo's primary checkout when it is clean and on that branch.
# fast_forward_primary.py does the work; this launcher says so out loud when it
# cannot run (a missing python3 or a broken import), since a traceback reads as
# a hook that did nothing. Always exits 0.

set -u
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
event="$(cat)"

if out="$(printf '%s' "$event" | python3 -I "$here/fast_forward_primary.py" 2>/dev/null)"; then
  [ -z "$out" ] || printf '%s\n' "$out"
  exit 0
fi
case "$event" in
  *push*) printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PostToolUse","additionalContext":"fast-forward-primary: could not run (fast_forward_primary.py failed); nothing synced."}}' ;;
esac
exit 0
