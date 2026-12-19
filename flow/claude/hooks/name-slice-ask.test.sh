#!/usr/bin/env bash
# Contract test for name-slice-ask.sh: a synthetic PreToolUse event on stdin,
# a scratch HOME holding settings.json and run files -> an `ask` whose reason
# names the worker (a slice or a plain ticket's), or no output at all. Also
# the two lines of the repo's settings.json that ship with it (#2397). Runs offline; no real session or
# run file is touched.
# Run: bash flow/claude/hooks/name-slice-ask.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/name-slice-ask.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fails=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; echo "  rc: $rc out: $out"; fails=1; }

settings='{"permissions":{"allow":["Bash(echo *)"],"ask":["Bash(taskkill*obs64*)","Bash(rm *)","Bash(git push:*)","Bash(make deploy)","Bash(bash -c *e2e.sh*--main-monitor*)","Read(secret)"]}}'
# fresh_home -> a new HOME under $tmp with the settings above and no run file
n=0
fresh_home() {
  n=$((n + 1)); home="$tmp/home$n"
  mkdir -p "$home/.claude" "$home/.cache/spec-run"
  printf '%s\n' "$settings" > "$home/.claude/settings.json"
}
# runfile <run-id> <agent> <ticket>... -> a run file with one clump
runfile() {
  local run="$1" agent="$2"; shift 2
  jq -n --arg run "$run" --arg agent "$agent" --args \
    '{run_id:$run, slots:5, controller:"ctl", repo:"/r",
      clumps:[{tickets:($ARGS.positional|map(tonumber)), workspace:"/w", agent:$agent, landed:null}]}' "$@" \
    > "$home/.cache/spec-run/$run.json"
}
# run <command> [agent_id] -> sets $out $rc
run() {
  out=$(jq -nc --arg c "$1" --arg a "${2:-}" \
          '{hook_event_name:"PreToolUse",tool_name:"Bash",tool_input:{command:$c}}
           + (if $a == "" then {} else {agent_id:$a, agent_type:"claude"} end)' \
        | env -u SPEC_RUN_CACHE_DIR HOME="$home" bash "$hook" 2>&1); rc=$?
}
reason() { jq -r '.hookSpecificOutput.permissionDecisionReason' <<<"$out" 2>/dev/null; }
# expect_ask <name> <substring of the reason>...
expect_ask() {
  local name="$1" want; shift
  if [ "$rc" != 0 ] || [ "$(jq -r '.hookSpecificOutput.hookEventName + " " + .hookSpecificOutput.permissionDecision' <<<"$out" 2>/dev/null)" != "PreToolUse ask" ]; then
    fail "$name — want an ask"; return
  fi
  for want in "$@"; do
    [[ "$(reason)" == *"$want"* ]] || { fail "$name — reason lacks '$want'"; return; }
  done
  pass "$name"
}
expect_silent() { [ "$rc" = 0 ] && [ -z "$out" ] && pass "$1" || fail "$1 — want no output"; }

kill='taskkill.exe /IM obs64-canary-none.exe'

fresh_home; runfile spec-2381-x ag1 2397 2398
run "$kill" ag1
expect_ask "a matching subagent call names its worker's tickets and run id" "worker #2397 #2398 of run spec-2381-x"

fresh_home; runfile plain-2905 ag2 2905
run "$kill" ag2
expect_ask "a plain worker's run file, outside any spec run, names its ticket" "worker #2905 of run plain-2905"

fresh_home; runfile spec-2381-x ag1 2397 2398
run "$kill" ag-unknown
expect_ask "with no clump for the agent id the reason names the agent id" "ag-unknown"
[[ "$(reason)" != *spec-2381-x* ]] && pass "…and names no run" || fail "an unmatched agent id named a run"

run "$kill"
expect_silent "a main-session call (no agent_id) gets no output"

run "taskkill.exe /IM notepad.exe" ag1
expect_silent "a command matching no ask pattern gets no output"

# The glob grammar, as code.claude.com/docs/en/permissions states it.
for c in 'rm -rf build' 'rm' 'git push origin x' 'git push' 'make deploy' \
         'cd /tmp && rm -rf x' 'ls; rm x' 'FOO=1 rm x' 'timeout 5 rm x' \
         'echo "$(rm x)"' "bash -c 'cd d && rm x'" \
         "bash -c 'e2e.sh --main-monitor'" $'ls\nrm x'; do
  run "$c" ag1; expect_ask "asks: ${c//$'\n'/\\n}" "#2397"
done
for c in 'rmdir x' 'make deploy now' 'echo rm x' 'echo "a; rm x"' 'git status' \
         $'cat <<EOF\nrm x\nEOF' 'ls # ; rm x' 'cat secret'; do
  run "$c" ag1; expect_silent "silent: ${c//$'\n'/\\n}"
done

# Errors: nothing is printed, so Claude's own ask still applies.
fresh_home; rm "$home/.claude/settings.json"
run "$kill" ag1; expect_silent "a missing settings.json gives no output"
fresh_home; printf '{"permissions":' > "$home/.claude/settings.json"
run "$kill" ag1; expect_silent "a truncated settings.json gives no output"
fresh_home; printf '{"permissions":{"ask":"Bash(taskkill*)"}}' > "$home/.claude/settings.json"
run "$kill" ag1; expect_silent "an ask list that is not a list gives no output"
fresh_home; printf '{"run_id":' > "$home/.cache/spec-run/broken.json"
run "$kill" ag1; expect_silent "a truncated run file, no clump found elsewhere, gives no output"
runfile spec-good ag1 2397
run "$kill" ag1; expect_ask "a truncated run file does not hide a clump found in another" "#2397" "spec-good"
fresh_home; printf '{"run_id":"bad","clumps":[{}]}' > "$home/.cache/spec-run/bad.json"
run "$kill" ag1; expect_silent "a run file runfile.py refuses gives no output"
# The cache holds lists and other JSON beside the run files.
fresh_home; printf '[1]' > "$home/.cache/spec-run/r.candidates.json"; printf '{"a":1}' > "$home/.cache/spec-run/ws.json"
run "$kill" ag1; expect_ask "files that are not run files are passed over" "ag1"
fresh_home; rmdir "$home/.cache/spec-run"
run "$kill" ag1; expect_ask "no run cache at all: the reason names the agent id" "ag1"
fresh_home
out=$(printf 'not json' | env HOME="$home" bash "$hook" 2>&1); rc=$?
expect_silent "an unreadable event gives no output"

# The repo's settings.json, on disk.
repo_settings="$here/../settings.json"
out=$(jq -r '.disableAgentView' "$repo_settings"); rc=$?
[ "$out" = true ] && pass "settings.json turns the agent view off" || fail "disableAgentView is not true"
out=$(jq -r '.hooks.PreToolUse[] | select(.matcher == "Bash") | .hooks[].command' "$repo_settings"); rc=$?
grep -qx 'bash /home/caneff/.agents/skills/flow/claude/hooks/name-slice-ask.sh' <<<"$out" \
  && pass "settings.json registers the hook on PreToolUse Bash" || fail "the hook is not registered"

exit "$fails"
