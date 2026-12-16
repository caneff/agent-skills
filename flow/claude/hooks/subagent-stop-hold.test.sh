#!/usr/bin/env bash
# Contract test for subagent-stop-hold.sh: a synthetic SubagentStop event on
# stdin, a scratch HOME holding run files -> a block decision or no output.
# Runs offline. Run: bash flow/claude/hooks/subagent-stop-hold.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/subagent-stop-hold.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fails=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; echo "  rc: $rc out: $out"; fails=1; }

n=0
# fresh_home <clump-json-extras> -> new HOME with a run file whose clump has agent ag1
fresh_home() {
  n=$((n + 1)); home="$tmp/home$n"
  mkdir -p "$home/.cache/spec-run"
  jq -n --argjson x "$1" \
    '{run_id:"r1", slots:5, controller:"ctl", repo:"/r",
      clumps:[({tickets:[2907], workspace:"/w", agent:"ag1", landed:null} + $x)]}' \
    > "$home/.cache/spec-run/r1.json"
}
# run <agent> <message> [extra event json] -> sets $out $rc
run() {
  out=$(jq -nc --arg a "$1" --arg m "$2" --argjson x "${3:-{\}}" \
          '{hook_event_name:"SubagentStop", agent_id:$a, last_assistant_message:$m} + $x' \
        | env -u SPEC_RUN_CACHE_DIR HOME="$home" bash "$hook" 2>&1); rc=$?
}
expect_block() {
  [ "$rc" = 0 ] && [ "$(jq -r .decision <<<"$out" 2>/dev/null)" = block ] \
    && [[ "$(jq -r .reason <<<"$out")" == *"#2907"* ]] && pass "$1" || fail "$1 — want a block naming #2907"
}
expect_pass() { [ "$rc" = 0 ] && [ -z "$out" ] && pass "$1" || fail "$1 — want no output"; }

fresh_home '{}'
run ag1 "I will continue later."
expect_block "open ticket, no PR, no job, no question is blocked"
run ag1 "I will continue later."
expect_pass "the second stop goes through"

fresh_home '{}'
run ag1 "x" '{"stop_hook_active":true}'
expect_pass "a stop already continued by a hook goes through"

fresh_home '{"pr_up":950}'
run ag1 "done"
expect_pass "a PR up goes through"

fresh_home '{"job":{"state":"running","cores":8}}'
run ag1 "waiting"
expect_pass "a live job goes through"

fresh_home '{}'
run ag1 $'Blocked.\nShould I rename the flag?'
expect_pass "a question in the last message goes through"

fresh_home '{"landed":"abc123"}'
run ag1 "done"
expect_pass "a landed clump goes through"

fresh_home '{}'
run other "x"
expect_pass "an agent with no clump goes through"

fresh_home '{}'
echo 'not json' > "$home/.cache/spec-run/r1.json"
run ag1 "x"
expect_pass "an unreadable run file goes through"

fresh_home '{}'
out=$(echo 'garbage' | HOME="$home" bash "$hook" 2>&1); rc=$?
expect_pass "an unreadable event goes through"

fresh_home '{"pr_up":950}'
run ag1 $'PR up: https://x/pull/1\nTip: abc'
[ "$rc" = 0 ] && [[ "$(jq -r .reason <<<"$out" 2>/dev/null)" == *"Seam run at"* ]] \
  && pass "a PR up with no seam line is blocked, naming the line" || fail "PR up without seam line — want a block"
run ag1 $'PR up: https://x/pull/1\nTip: abc'
expect_pass "the second such stop goes through"

fresh_home '{"pr_up":950}'
run ag1 $'PR up: https://x/pull/1\nSeam run at: 0123'
expect_pass "a PR up with Seam run at goes through"
run ag1 $'PR up: https://x/pull/1\nSeam deferred at: 0123 | x'
expect_pass "a PR up with Seam deferred at goes through"

exit "$fails"
