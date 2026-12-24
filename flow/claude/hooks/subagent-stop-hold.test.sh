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
    '{run_id:"r1", controller:"ctl", repo:"/r",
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
expect_pass "a clump with a PR recorded goes through"

fresh_home '{"job":{"state":"running","cores":8}}'
run ag1 "waiting"
expect_pass "a live job goes through"

fresh_home '{}'
run ag1 $'Blocked.\nShould I rename the flag?'
expect_pass "a question in the last message goes through"

fresh_home '{}'
run ag1 "#2907 is blocked: the seam needs a herdr that is down"
expect_pass "a one-line stop saying what blocks it goes through"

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

# The live path (#2583, review C1): the run file only as `runfile.py start` and
# `clump` leave it, and the report block of implement/references/pr.md. Nothing has recorded
# a PR when the worker stops, so the stop goes through on the report itself,
# and the hook records the PR on the clump for cleanup to read.
runfile="$here/../../../implement-spec/runfile.py"
live_home() { # live_home [AGENTS.md text] -> HOME and a checkout /repo with clump #2907 of run plain-2907, agent ag1
  n=$((n + 1)); home="$tmp/home$n"; repo="$tmp/repo$n"
  mkdir -p "$home" "$repo"
  git -C "$repo" init -q
  [ -n "${1:-}" ] && printf '%s\n' "$1" > "$repo/AGENTS.md"
  HOME="$home" env -u SPEC_RUN_CACHE_DIR python3 "$runfile" start plain-2907 --repo "$repo" >/dev/null &&
  HOME="$home" env -u SPEC_RUN_CACHE_DIR python3 "$runfile" clump plain-2907 --tickets 2907 \
    --workspace "$repo/.claude/worktrees/agent-ag1" --agent ag1 >/dev/null
}
recorded_pr() { jq -r '.clumps[0].pr_up' "$home/.cache/spec-run/plain-2907.json"; }
report=$'PR up: https://github.com/caneff/agent-skills/pull/950\nLast reviewed sha: abc\nCLEAN observed at: abc\nSeam run at: 0123\nController: you dispatched me; merge this PR, then run:\n  cd /r && merge-cleanup --repo /r implement-2907'

live_home
run ag1 "$report"
expect_pass "a complete PR up from a clump as runfile.py leaves it goes through"
[ "$(recorded_pr)" = 950 ] && pass "the PR the report names is recorded on the clump" \
  || { out=$(recorded_pr); fail "pr_up not recorded"; }

live_home
run ag1 $'PR up: https://x/pull/951\nLast reviewed sha: n/a — slice of spec-2583, no review wave'
[ "$rc" = 0 ] && [[ "$(jq -r .reason <<<"$out" 2>/dev/null)" == *"Seam run at"* ]] \
  && pass "a slice PR up with no seam line, CI not declared, is held" || fail "slice without CI — want a seam hold"

live_home $'## End-to-end seam\n\n- **Seam**: `bash t.sh`\n- **CI**: runs the seam on PRs into spec-<p>'
run ag1 $'PR up: https://x/pull/951\nLast reviewed sha: n/a — slice of spec-2583, no review wave'
expect_pass "a slice PR up with no seam line in a repo whose CI runs the seam goes through"
[ "$(recorded_pr)" = 951 ] && pass "that slice's PR is recorded" || { out=$(recorded_pr); fail "slice pr_up not recorded"; }

# A crash of the Python judge is kept in ~/.claude/subagent-stop-hold.log; the
# stop still goes through with no output.
crashbin="$tmp/crashbin"; mkdir -p "$crashbin"
printf '#!/usr/bin/env bash\necho "hold boom" >&2\nexit 1\n' > "$crashbin/python3"; chmod +x "$crashbin/python3"
fresh_home '{}'
out=$(jq -nc '{hook_event_name:"SubagentStop", agent_id:"ag1"}' \
      | env -u SPEC_RUN_CACHE_DIR HOME="$home" PATH="$crashbin:$PATH" bash "$hook" 2>&1); rc=$?
expect_pass "a crashing judge lets the stop through"
grep -q "hold boom" "$home/.claude/subagent-stop-hold.log" 2>/dev/null \
  && pass "a judge crash is logged" || fail "a judge crash left no line in subagent-stop-hold.log"

# The wiring (#2583, review C9): settings.json runs this hook on SubagentStop.
out=$(jq -r '.hooks.SubagentStop[].hooks[].command' "$here/../settings.json" 2>&1); rc=$?
[[ "$out" == *"/flow/claude/hooks/subagent-stop-hold.sh" ]] \
  && pass "settings.json wires the hook to SubagentStop" || fail "SubagentStop does not run subagent-stop-hold.sh"

exit "$fails"
