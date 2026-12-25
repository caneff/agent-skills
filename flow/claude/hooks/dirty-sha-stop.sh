#!/usr/bin/env bash
# Stop hook: a session may not report HEAD's sha over a dirty tree. A reply
# reports it when it holds a 7-40 hex token that is a prefix of the cwd's HEAD.
# Blocks once, listing the dirty paths; a stop a hook already continued passes,
# and is logged when the tree is still dirty. Every top-level session is judged
# here, `drain`'s hosted spec run included; a subagent never fires this hook:
# subagent-stop-hold.py judges those. A missing jq, or an event whose
# `last_assistant_message` is not a string, passes but is logged to
# ~/.claude/dirty-sha-stop.log, never silent.
set -u
log="$HOME/.claude/dirty-sha-stop.log"
note() { mkdir -p "$(dirname "$log")"; printf '%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$1" "$2" >> "$log"; }

command -v jq >/dev/null 2>&1 || { note "jq-missing" "every stop passes unchecked"; exit 0; }
event="$(cat)"
cwd="$(jq -r '.cwd // ""' <<<"$event" 2>/dev/null)"
# The Stop event carries the reply itself.
reply="$(jq -r '.last_assistant_message // ""' <<<"$event" 2>/dev/null)" || {
  note "event-unreadable" "the Stop event was not JSON; every stop on it passes unchecked"
  exit 0
}
if ! jq -e '.last_assistant_message | type == "string"' >/dev/null 2>&1 <<<"$event"; then
  note "no-last-message" "$cwd: the Stop event has no last_assistant_message; this stop passes unchecked"
  exit 0
fi

head_sha="$(git -C "$cwd" rev-parse HEAD 2>/dev/null)" || exit 0
[ -n "$reply" ] || exit 0

named=false
while IFS= read -r tok; do
  [[ "$head_sha" == "$tok"* ]] && { named=true; break; }
done < <(grep -oE '\b[0-9a-f]{7,40}\b' <<<"$reply")
[ "$named" = true ] || exit 0

active=false
jq -e '.stop_hook_active == true' >/dev/null 2>&1 <<<"$event" && active=true

dirty="$(git -C "$cwd" status --porcelain 2>&1)" || {
  if [ "$active" = true ]; then note "status-failed" "$cwd: stop already continued once; ${dirty%%$'\n'*}"; exit 0; fi
  jq -nc --arg d "$dirty" '{decision:"block", reason:("Your last reply names HEAD, but git could not check the tree, so it was not judged clean: " + $d)}'
  exit 0
}
[ -n "$dirty" ] || exit 0

if [ "$active" = true ]; then
  note "passed-dirty" "$cwd: stop already continued once; ${dirty%%$'\n'*}"
  exit 0
fi
jq -nc --arg sha "${head_sha:0:7}" --arg d "$dirty" '{decision:"block", reason:
  ("Your last reply names commit " + $sha + " but the tree has uncommitted changes:\n" + $d +
   "\nCommit them, or say in your reply which of these are not your own work, then report again.")}'
