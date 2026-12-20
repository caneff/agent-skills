#!/usr/bin/env bash
# Contract test for dirty-sha-stop.sh (#2715): a synthetic Stop event on stdin,
# a synthetic transcript, and a scratch git repo as the event's cwd -> a
# {"decision":"block"} on stdout when the last reply names HEAD's sha over a
# dirty tree, and nothing otherwise. Runs offline.
# Run: bash flow/claude/hooks/dirty-sha-stop.test.sh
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

# A transcript: a human prompt, then one assistant reply carrying $2.
transcript() { # <file> <reply text> [<first human prompt>]
  jq -nc --arg p "${3:-hello}" '{type:"user",origin:{kind:"human"},message:{role:"user",content:$p}}' > "$1"
  jq -nc --arg t "$2" '{type:"assistant",message:{role:"assistant",content:[{type:"text",text:$t}]}}' >> "$1"
}
short="$tmp/short.jsonl";  transcript "$short" "Landed as $head_short, done."
full="$tmp/full.jsonl";    transcript "$full" "Landed as $head_full."
other="$tmp/other.jsonl";  transcript "$other" "Landed as deadbeef1, done."
none="$tmp/none.jsonl";    transcript "$none" "Nothing to report."
brief='<command-message>implement</command-message>
<command-name>/implement-spec</command-name>
<command-args>77 --slots 5 --controller "drain"</command-args>'
worker="$tmp/worker.jsonl"; transcript "$worker" "PR up at $head_short" "$brief"

fails=0
OUT=""
check() { # <label> <want: block|pass> <transcript> <cwd> [stop_hook_active]
  # Runs the hook; stdout and stderr land in $OUT. A pass is exit 0 and no
  # output at all (acceptance criterion 3), a block is the decision JSON.
  local res rc got=pass
  res=$(jq -nc --arg t "$3" --arg c "$4" --argjson a "${5:-false}" \
          '{transcript_path:$t, cwd:$c, stop_hook_active:$a}' | bash "$hook" 2>&1; echo "rc=${PIPESTATUS[1]}")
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
check "a top-level session carrying a drain brief is judged like any other" block "$worker" "$repo"

nogit="$tmp/nogit"; mkdir "$nogit"
check "non-repo cwd passes" pass "$short" "$nogit"
check "missing cwd passes" pass "$short" "$tmp/gone"

# A git that cannot read the tree is not a clean tree: block, say so, and let
# a continued stop through with a log line.
bad="$tmp/bad"; git init -q -b main "$bad"; fixture_identity "$bad" "$tmp" || exit 2
git -C "$bad" commit -q --allow-empty -m base
transcript "$tmp/bad.jsonl" "Landed as $(git -C "$bad" rev-parse --short HEAD)."
echo garbage > "$bad/.git/index"
check "a failing git status blocks, not passes as clean" block "$tmp/bad.jsonl" "$bad"
[[ "$(reason)" == *"could not"* ]] \
  && echo "PASS the reason says the tree could not be checked" || { echo "FAIL unjudgeable-tree reason: $OUT"; fails=1; }
rm -f "$HOME/.claude/dirty-sha-stop.log"
check "a failing git status on a continued stop passes" pass "$tmp/bad.jsonl" "$bad" true
grep -q status-failed "$HOME/.claude/dirty-sha-stop.log" 2>/dev/null \
  && echo "PASS a failing status is logged" || { echo "FAIL no status-failed log line"; fails=1; }

# A transcript jq cannot read (a directory) is logged, not read as "no reply".
rm -f "$HOME/.claude/dirty-sha-stop.log"
mkdir "$tmp/tdir"
check "an unreadable transcript passes" pass "$tmp/tdir" "$repo"
grep -q transcript-unreadable "$HOME/.claude/dirty-sha-stop.log" 2>/dev/null \
  && echo "PASS an unreadable transcript is logged" || { echo "FAIL no transcript-unreadable log line"; fails=1; }

# Only the LAST reply counts: an earlier sha mention, then a later reply without.
multi="$tmp/multi.jsonl"; transcript "$multi" "Landed as $head_short."
jq -nc '{type:"assistant",message:{role:"assistant",content:[{type:"text",text:"All set."}]}}' >> "$multi"
check "an earlier reply's sha does not count" pass "$multi" "$repo"

# Without jq the hook cannot read anything: it logs, never stays silent.
rm -f "$HOME/.claude/dirty-sha-stop.log"
mkdir -p "$tmp/nojq"
for c in bash mkdir date dirname readlink; do ln -s "$(command -v "$c")" "$tmp/nojq/$c"; done
jq -nc --arg t "$short" --arg c "$repo" '{transcript_path:$t, cwd:$c}' \
  | PATH="$tmp/nojq" "$tmp/nojq/bash" "$hook" >/dev/null 2>&1
grep -q jq-missing "$HOME/.claude/dirty-sha-stop.log" 2>/dev/null \
  && echo "PASS a missing jq is logged" || { echo "FAIL no jq-missing log line"; fails=1; }

git -C "$repo" add pending.txt; git -C "$repo" commit -q -m pending
new_short=$(git -C "$repo" rev-parse --short HEAD)
transcript "$tmp/new.jsonl" "Landed as $new_short."
check "committed tree passes" pass "$tmp/new.jsonl" "$repo"

exit "$fails"
