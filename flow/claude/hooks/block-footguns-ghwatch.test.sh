#!/usr/bin/env bash
# Contract test for block-footguns.py's gh watch guard (#3050): `gh run watch`
# and `gh pr checks --watch` need an interval of 30 s or more.
# Run: bash flow/claude/hooks/block-footguns-ghwatch.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/block-footguns.py"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0

run() {
  printf '%s' "$1" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' > "$tmp/in.json"
  err=$(timeout 10 python3 -I "$hook" < "$tmp/in.json" 2>&1 >"$tmp/out"); rc=$?
}
blocks() {
  run "$2"
  if [ "$rc" = 2 ] && [[ "$err" == *"-i 60"* ]]; then echo "PASS: $1"
  else echo "FAIL: $1 — want exit 2 naming '-i 60', got $rc: $err"; fails=1; fi
}
allows() {
  run "$2"
  if [ "$rc" = 0 ] && [ ! -s "$tmp/out" ] && [ -z "$err" ]; then echo "PASS: $1"
  else echo "FAIL: $1 — want silent exit 0, got $rc: $err $(cat "$tmp/out")"; fails=1; fi
}

blocks "bare run watch" 'gh run watch 123'
blocks "run watch -i 5" 'gh run watch 123 -i 5'
blocks "run watch --interval=29" 'gh run watch 123 --interval=29'
blocks "run watch -i5" 'gh run watch 123 -i5'
blocks "run watch with exit-status only" 'gh run watch 123 --exit-status'
blocks "pr checks --watch bare" 'gh pr checks 9 --watch'
blocks "pr checks --watch -i 10" 'gh pr checks 9 --watch -i 10'
blocks "watch after -R" 'gh -R o/r run watch 1'
blocks "watch inside job-run bash -c" "job-run --name w -- bash -c 'gh run watch 1 --exit-status'"
blocks "watch behind job-run directly" 'job-run --name w -- gh run watch 1'
blocks "non-numeric interval" 'gh run watch 1 -i "$N"'
blocks "last interval wins" 'gh run watch 1 -i 60 -i 5'
allows "run watch -i 60" 'gh run watch 123 -i 60'
allows "run watch --interval=60" 'gh run watch 123 --interval=60'
allows "run watch --interval 60" 'gh run watch 123 --interval 60'
allows "pr checks --watch -i 60" 'gh pr checks 9 --watch -i 60'
allows "pr checks without --watch" 'gh pr checks 9'
allows "run view" 'gh run view 123'
allows "grep for the text" 'grep "gh run watch" notes.md'
allows "watch inside job-run bash -c at 60" "job-run --name w -- bash -c 'gh run watch 1 -i 60'"

exit $fails
