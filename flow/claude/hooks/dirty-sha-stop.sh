#!/usr/bin/env bash
# Stop hook (#2715): a session may not report HEAD's sha over a dirty tree.
#
# Contract: read the Stop event JSON on stdin. When the session's last
# assistant reply contains a 7-40 hex token that is a prefix of the cwd's
# `git rev-parse HEAD`, and `git status --porcelain` in the cwd is non-empty,
# print {"decision":"block","reason":...} listing the dirty paths, so the
# session commits them or says which are not its own work.
# Passes silently for: a worker session (its transcript opens with an
# `/implement` brief carrying `--controller`; subagent-stop-hold.py covers it),
# a cwd that is not a git repo, a clean tree, a reply naming no HEAD sha.
# Blocks once: a stop already continued by a hook (`stop_hook_active`) passes,
# and is logged when the tree is still dirty. A missing jq also passes
# but is logged to ~/.claude/dirty-sha-stop.log, never silent.
set -u
hook_dir="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
log="$HOME/.claude/dirty-sha-stop.log"
note() { mkdir -p "$(dirname "$log")"; printf '%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$1" "$2" >> "$log"; }

command -v jq >/dev/null 2>&1 || { note "jq-missing" "every stop passes unchecked"; exit 0; }
event="$(cat)"
transcript="$(jq -r '.transcript_path // ""' <<<"$event" 2>/dev/null)"
cwd="$(jq -r '.cwd // ""' <<<"$event" 2>/dev/null)"
[ -r "$transcript" ] || exit 0

head_sha="$(git -C "$cwd" rev-parse HEAD 2>/dev/null)" || exit 0

# The last assistant entry that carries text. A read jq cannot finish is
# logged, never taken for "no reply".
reply="$(jq -nR '[inputs | fromjson? | objects
    | select(.type == "assistant")
    | [.message.content | if type == "string" then . else (.[]? | .text? // empty) end] | join("\n")
    | select(. != "")] | last // ""' -r "$transcript" 2>/dev/null)" || {
  note "transcript-unreadable" "$transcript: jq could not read it; every stop on it passes unchecked"
  exit 0
}
[ -n "$reply" ] || exit 0

named=false
while IFS= read -r tok; do
  [[ "$head_sha" == "$tok"* ]] && { named=true; break; }
done < <(grep -oE '\b[0-9a-f]{7,40}\b' <<<"$reply")
[ "$named" = true ] || exit 0

# A worker's transcript opens with an `/implement` brief carrying
# `--controller`; subagent-stop-hold.py judges a worker, so it passes here.
worker_brief() { # <transcript> -> the brief's ticket number on stdout, or empty
  jq -nc '[inputs | fromjson? | objects]' -R "$1" 2>/dev/null | jq -r '
    [.[] | select(.type == "user" and .origin.kind == "human")
         | .message.content | strings
         | capture("<command-name>/implement(-spec)?</command-name>\\s*<command-args>(?<n>[0-9]+)\\b[^<]*--controller \"(?<c>[^\"]+)\"")]
    | first // empty | .n'
}
[ -z "$(worker_brief "$transcript")" ] || exit 0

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
