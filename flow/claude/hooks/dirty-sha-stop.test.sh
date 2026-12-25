#!/usr/bin/env bash
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/dirty-sha-stop.sh"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home"; mkdir -p "$HOME"

repo="$tmp/repo"
git init -q -b main "$repo"
. "$here/../../../tests/fixture-identity.sh"
fixture_identity "$repo" "$tmp" || exit 2
git -C "$repo" commit -q --allow-empty -m base
head_full=$(git -C "$repo" rev-parse HEAD)
head_short=$(git -C "$repo" rev-parse --short HEAD)

short="Landed as $head_short, done."
full="Landed as $head_full."
other="Landed as deadbeef1, done."
none="Nothing to report."
worker="PR up at $head_short"

fails=0
OUT=""
check() { # <label> <want: block|pass> <last reply text> <cwd> [stop_hook_active]
  local res rc got=pass
  res=$(jq -nc --arg t "$3" --arg c "$4" --argjson a "${5:-false}" \
          '{last_assistant_message:$t, cwd:$c, stop_hook_active:$a}' | bash "$hook" 2>&1; echo "rc=${PIPESTATUS[1]}")
  rc="${res##*rc=}"; OUT="${res%rc=*}"
  jq -e '.decision == "block"' >/dev/null 2>&1 <<<"$OUT" && got=block
  if [ "$got" = pass ] && { [ "$rc" != 0 ] || [ -n "$OUT" ]; }; then got="pass-with-rc=$rc-output=$OUT"; fi
  if [ "$got" = "$2" ]; then echo "PASS $1"; else echo "FAIL $1: want $2, got $got"; fails=1; fi
}
reason() { jq -r '.reason // ""' <<<"$OUT"; }

check "clean tree, sha named: passes with no output" pass "$short" "$repo"

echo x > "$repo/pending.txt"
check "dirty tree + short sha blocks" block "$short" "$repo"
grep -q 'pending.txt' <<<"$(reason)" \
  && echo "PASS the reason names the dirty file" || { echo "FAIL reason does not name pending.txt: $OUT"; fails=1; }
check "dirty tree + full 40-hex sha blocks" block "$full" "$repo"
check "stop_hook_active true passes" pass "$short" "$repo" true
check "a reply naming another sha passes" pass "$other" "$repo"
check "a reply naming no sha passes" pass "$none" "$repo"
check "a reply naming HEAD from any session is judged" block "$worker" "$repo"

nogit="$tmp/nogit"; mkdir "$nogit"
check "non-repo cwd passes" pass "$short" "$nogit"
check "missing cwd passes" pass "$short" "$tmp/gone"

bad="$tmp/bad"; git init -q -b main "$bad"; fixture_identity "$bad" "$tmp" || exit 2
git -C "$bad" commit -q --allow-empty -m base
badreply="Landed as $(git -C "$bad" rev-parse --short HEAD)."
echo garbage > "$bad/.git/index"
check "a failing git status blocks, not passes as clean" block "$badreply" "$bad"
[[ "$(reason)" == *"could not"* ]] \
  && echo "PASS the reason says the tree could not be checked" || { echo "FAIL unjudgeable-tree reason: $OUT"; fails=1; }
rm -f "$HOME/.claude/dirty-sha-stop.log"
check "a failing git status on a continued stop passes" pass "$badreply" "$bad" true
grep -q status-failed "$HOME/.claude/dirty-sha-stop.log" 2>/dev/null \
  && echo "PASS a failing status is logged" || { echo "FAIL no status-failed log line"; fails=1; }

rm -f "$HOME/.claude/dirty-sha-stop.log"
out=$(jq -nc --arg c "$repo" '{cwd:$c, last_assistant_message:null}' | bash "$hook" 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ -z "$out" ]; } && echo "PASS an event without the reply passes silently on stdout" || { echo "FAIL no-reply event: rc=$rc $out"; fails=1; }
grep -q no-last-message "$HOME/.claude/dirty-sha-stop.log" 2>/dev/null   && echo "PASS an event without the reply is logged" || { echo "FAIL no no-last-message log line"; fails=1; }

rm -f "$HOME/.claude/dirty-sha-stop.log"
mkdir -p "$tmp/nojq"
for c in bash mkdir date dirname readlink; do ln -s "$(command -v "$c")" "$tmp/nojq/$c"; done
jq -nc --arg t "$short" --arg c "$repo" '{last_assistant_message:$t, cwd:$c}' \
  | PATH="$tmp/nojq" "$tmp/nojq/bash" "$hook" >/dev/null 2>&1
grep -q jq-missing "$HOME/.claude/dirty-sha-stop.log" 2>/dev/null \
  && echo "PASS a missing jq is logged" || { echo "FAIL no jq-missing log line"; fails=1; }

git -C "$repo" add pending.txt; git -C "$repo" commit -q -m pending
new_short=$(git -C "$repo" rev-parse --short HEAD)
check "committed tree passes" pass "Landed as $new_short." "$repo"

exit "$fails"
