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
<command-name>/implement</command-name>
<command-args>77 --tier heavy --controller "ctl"</command-args>'
worker="$tmp/worker.jsonl"; transcript "$worker" "PR up at $head_short" "$brief"

fails=0
run() { # <transcript> <cwd> [stop_hook_active] -> hook stdout
  jq -nc --arg t "$1" --arg c "$2" --argjson a "${3:-false}" \
    '{transcript_path:$t, cwd:$c, stop_hook_active:$a}' | bash "$hook" 2>/dev/null
}
check() { # <label> <want: block|pass> <output>
  local got=pass
  jq -e '.decision == "block"' >/dev/null 2>&1 <<<"$3" && got=block
  if [ "$got" = "$2" ]; then echo "PASS $1"; else echo "FAIL $1: want $2, got $got ($3)"; fails=1; fi
}

check "clean tree, sha named: passes, no output" pass "$(run "$short" "$repo")"
[ -z "$(run "$short" "$repo")" ] && echo "PASS clean tree prints nothing" || { echo "FAIL clean tree printed output"; fails=1; }

echo x > "$repo/pending.txt"
out=$(run "$short" "$repo")
check "dirty tree + short sha blocks" block "$out"
grep -q 'pending.txt' <<<"$(jq -r '.reason // ""' <<<"$out")" \
  && echo "PASS the reason names the dirty file" || { echo "FAIL reason does not name pending.txt: $out"; fails=1; }
check "dirty tree + full 40-hex sha blocks" block "$(run "$full" "$repo")"
check "stop_hook_active true passes" pass "$(run "$short" "$repo" true)"
check "a reply naming another sha passes" pass "$(run "$other" "$repo")"
check "a reply naming no sha passes" pass "$(run "$none" "$repo")"
check "a worker transcript passes" pass "$(run "$worker" "$repo")"

nogit="$tmp/nogit"; mkdir "$nogit"
check "non-repo cwd passes" pass "$(run "$short" "$nogit")"
check "missing cwd passes" pass "$(run "$short" "$tmp/gone")"

# Only the LAST reply counts: an earlier sha mention, then a later reply without.
multi="$tmp/multi.jsonl"; transcript "$multi" "Landed as $head_short."
jq -nc '{type:"assistant",message:{role:"assistant",content:[{type:"text",text:"All set."}]}}' >> "$multi"
check "an earlier reply's sha does not count" pass "$(run "$multi" "$repo")"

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
check "committed tree passes" pass "$(run "$tmp/new.jsonl" "$repo")"

exit "$fails"
