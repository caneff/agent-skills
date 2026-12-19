#!/usr/bin/env bash
# Contract test for wrap-background-jobs.sh, the wrap/skip/deny decision: which
# calls are passed through, denied or wrapped, with the contrast cases beside
# them. The stub PATHs make the job-run-absent branch reachable. What a wrapped
# call looks like and records is wrap-background-jobs.test.sh.
# Run: bash flow/claude/hooks/wrap-background-jobs-gate.test.sh
set -uo pipefail
# shellcheck source=wrap-background-jobs-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/wrap-background-jobs-testlib.sh" || exit 1

# A call the hook has no business touching says nothing at all.
silent() { # silent <name> <path-dir> <json>
  local got rc body
  got=$(fire "$2" "$3"); rc=${got%%|*}; body=${got#*|}
  [ "$rc" = 0 ] && [ -z "$body" ] && ok "$1" || no "$1" "rc=$rc body=$body"
}
# A call it wanted to wrap and could not passes through, but is not silent —
# see the systemMessage assertions below.
passthrough() { # passthrough <name> <path-dir> <json>
  local got rc body
  got=$(fire "$2" "$3"); rc=${got%%|*}; body=${got#*|}
  [ "$rc" = 0 ] && ! printf '%s' "$body" | grep -q updatedInput \
    && ok "$1" || no "$1" "rc=$rc body=$body"
}
silent "a foreground Bash call passes through untouched" withjr "$fg"
silent "a Bash call with no run_in_background field passes through untouched" withjr "$noflag"
silent "a command already running under job-run passes through untouched" withjr "$wrapped"
# A command is "already wrapped" only where a command can start. Merely naming
# the phrase, even in full, is an ordinary job and deserves its record.
mentions_wrapped() { # mentions_wrapped <expectation> <command>
  local want=$1 cmd=$2 body
  body=$(fire withjr "{\"hook_event_name\":\"PreToolUse\",\"tool_name\":\"Bash\",\"tool_use_id\":\"toolu_01AbCdEfGhIjKlMnOp\",\"tool_input\":{\"command\":$(printf '%s' "$cmd" | jq -Rs .),\"run_in_background\":true}}")
  body=${body#*|}
  local saw=skipped
  printf '%s' "$body" | jq -e '.hookSpecificOutput.updatedInput.command' >/dev/null 2>&1 && saw=wrapped
  [ "$saw" = "$want" ] && ok "$want: $cmd" || no "$want: $cmd" "saw $saw"
}
mentions_wrapped wrapped "grep -r job-run flow/bin"
mentions_wrapped wrapped "grep -r 'job-run --name ' flow/"
mentions_wrapped wrapped "echo 'use job-run --name x'"
mentions_wrapped skipped "job-run --name x -- true"
mentions_wrapped skipped "echo a; job-run --name x -- true"
# #2372: the first real command word, past assignments, `cd`, `command -v`
# checks and `bash -c`.
mentions_wrapped skipped "TESTS_JOBS=4 job-run --name x -- bash tests/all.sh"
mentions_wrapped skipped "cd /x && TESTS_JOBS=4 job-run --name x -- true"
mentions_wrapped skipped 'command -v job-run >/dev/null && JOB_RUN_TIMEOUT=0 job-run --name x -- true'
mentions_wrapped skipped "bash -c 'job-run --name x -- true'"
mentions_wrapped skipped "bash -lc 'cd /x; TESTS_JOBS=4 job-run --name x -- true'"
mentions_wrapped skipped 'cd /x && bash -c "command -v job-run && X=1 job-run --name x -- true"'
mentions_wrapped skipped "git pull && TESTS_JOBS=4 job-run --name x -- true"
mentions_wrapped skipped "false || exit 1; TESTS_JOBS=4 job-run --name x -- true"
mentions_wrapped wrapped "bash -c 'echo job-run --name x'"
mentions_wrapped wrapped "TESTS_JOBS=4 bash tests/all.sh"
mentions_wrapped wrapped "command -v job-run && python3 hunt.py"
mentions_wrapped wrapped "cd /x && make test"
# job-run refuses a trailing top-level & (#1901); wrapping one would fail the call.
mentions_wrapped skipped "sleep 5 &"
mentions_wrapped wrapped "true && true"
mentions_wrapped wrapped "echo 'q=a&b&'"
mentions_wrapped wrapped "echo x &&"
body=$(fire withjr '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"sleep 5 &","run_in_background":true}}'); body=${body#*|}
printf '%s' "$body" | jq -e '.systemMessage | test("trailing &")' >/dev/null 2>&1 \
  && ok "a trailing & passes through and says why" \
  || no "a trailing & passes through and says why" "$body"
silent "a non-Bash tool call passes through untouched" withjr "$other"
passthrough "a command the wrapper cannot take passes through" withjr "$nocmd"
passthrough "job-run missing from PATH passes through" nojr "$bg"

got=$(fire nojr "$bg"); body=${got#*|}
printf '%s' "$body" | jq -e '.systemMessage | test("no.*record"; "i")' >/dev/null 2>&1 \
  && ok "job-run missing from PATH says no record will exist" \
  || no "job-run missing from PATH says no record will exist" "$body"
got=$(fire withjr "$nocmd"); body=${got#*|}
printf '%s' "$body" | jq -e '.systemMessage | test("no.*record"; "i")' >/dev/null 2>&1 \
  && ok "an unwrappable command says no record will exist" \
  || no "an unwrappable command says no record will exist" "$body"
# A poll loop is refused, not wrapped (#1705): the one case where this hook
# denies, because a loop inside job-run is the spin the no-poll rule bans.
for loop in 'until [ "$(gh run list -q .[0].status)" = completed ]; do sleep 5; done' \
            'gh run rerun 1 && sleep 3 && gh run watch 1' \
            'while true; do sleep 5; done &'; do
  pj=$(jq -nc --arg c "$loop" '{hook_event_name:"PreToolUse",tool_name:"Bash",tool_use_id:"toolu_01AbCdEfGhIjKlMnOp",tool_input:{command:$c,run_in_background:true}}')
  got=$(fire withjr "$pj"); rc=${got%%|*}; body=${got#*|}
  [ "$rc" = 0 ] \
    && [ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
    && printf '%s' "$body" | jq -e '.hookSpecificOutput.permissionDecisionReason | test("pr_settle.py") and test("gh run watch")' >/dev/null 2>&1 \
    && ! printf '%s' "$body" | jq -e '.hookSpecificOutput.updatedInput' >/dev/null 2>&1 \
    && ok "a poll loop is denied naming pr_settle.py and gh run watch: $loop" \
    || no "a poll loop is denied naming pr_settle.py and gh run watch: $loop" "rc=$rc body=$body"
done

# An already-wrapped command still gets the poll-loop deny (#1705) for what
# follows job-run, which no job-run would judge.
for loop in 'TESTS_JOBS=4 job-run --name x -- true; until gh pr checks 5; do sleep 30; done' \
            "bash -c 'job-run --name x -- true; until gh pr checks 5; do sleep 30; done'" \
            'job-run --name x -- true; until gh pr checks 5; do sleep 30; done'; do
  pj=$(jq -nc --arg c "$loop" '{hook_event_name:"PreToolUse",tool_name:"Bash",tool_use_id:"toolu_01AbCdEfGhIjKlMnOp",tool_input:{command:$c,run_in_background:true}}')
  got=$(fire withjr "$pj"); body=${got#*|}
  [ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
    && ok "a poll loop behind job-run is denied: $loop" || no "a poll loop behind job-run is denied: $loop" "$body"
done
amp='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"TESTS_JOBS=4 job-run --name x -- true; sleep 9 &","run_in_background":true}}'
got=$(fire withjr "$amp"); body=${got#*|}
printf '%s' "$body" | jq -e '.systemMessage | test("trailing &")' >/dev/null 2>&1 \
  && ok "a wrapped command ending in & says why" || no "a wrapped command ending in & says why" "$body"
# The reader failing wraps the call and says so.
mkdir -p "$tmp/nopy"; cp -P "$tmp/withjr"/* "$tmp/nopy/"; rm "$tmp/nopy/python3"
printf '#!/bin/bash\nexit 1\n' > "$tmp/nopy/python3"; chmod +x "$tmp/nopy/python3"
nopy=$(jq -nc '{hook_event_name:"PreToolUse",tool_name:"Bash",tool_use_id:"toolu_01AbCdEfGhIjKlMnOp",tool_input:{command:"TESTS_JOBS=4 job-run --name x -- true",run_in_background:true}}')
got=$(fire nopy "$nopy"); body=${got#*|}
printf '%s' "$body" | jq -e '(.systemMessage | test("could not tell")) and .hookSpecificOutput.updatedInput' >/dev/null 2>&1 \
  && ok "a failed reader wraps the call and says so" || no "a failed reader wraps the call and says so" "$body"

blocked=0
for j in "$bg" "$fg" "$noflag" "$wrapped" "$other" "$nocmd" \
         '' 'not json at all' '{}' '{"tool_name":"Bash"}' \
         '{"tool_name":"Bash","tool_input":{"command":null,"run_in_background":true}}'; do
  for p in withjr nojr; do
    got=$(fire "$p" "$j"); rc=${got%%|*}; body=${got#*|}
    [ "$rc" = 0 ] || { no "no input shape produces a non-zero exit" "path=$p rc=$rc json=$j"; blocked=1; }
    printf '%s' "$body" | grep -q '"permissionDecision"' \
      && { no "no input shape produces a block" "path=$p json=$j body=$body"; blocked=1; }
  done
done
[ "$blocked" = 0 ] && ok "no input shape blocks, errors, or fails the tool call"

# #1929: a background witness-check.sh call is denied, naming the foreground.
wc_bg='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"bash ~/.agents/skills/multi-axis-code-review/witness-check.sh --id m1 --file a","run_in_background":true}}'
wc_fg='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"bash ~/.agents/skills/multi-axis-code-review/witness-check.sh --id m1 --file a","run_in_background":false}}'
wc_wrapped='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"job-run --name w -- bash witness-check.sh --id m1","run_in_background":true}}'
got=$(fire withjr "$wc_bg"); rc=${got%%|*}; body=${got#*|}
[ "$rc" = 0 ] \
  && [ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
  && [[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecisionReason')" == *foreground* ]] \
  && [ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput // "none"')" = none ] \
  && ok "a background witness-check.sh call is denied, naming the foreground" \
  || no "a background witness-check.sh call is denied, naming the foreground" "rc=$rc $body"
got=$(fire withjr "$wc_wrapped"); body=${got#*|}
[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
  && ok "a background witness-check.sh call already under job-run is denied too" \
  || no "a background witness-check.sh call already under job-run is denied too" "$body"
got=$(fire withjr "$wc_fg"); rc=${got%%|*}; body=${got#*|}
[ "$rc" = 0 ] && [ -z "$body" ] \
  && ok "a foreground witness-check.sh call produces no output" \
  || no "a foreground witness-check.sh call produces no output" "rc=$rc $body"
got=$(fire nojr "$wc_bg"); body=${got#*|}
[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
  && ok "the witness-check.sh deny does not depend on job-run being installed" \
  || no "the witness-check.sh deny does not depend on job-run being installed" "$body"

# A call that only mentions the script is an ordinary background job: wrapped, never denied.
wc_mention='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"rg -n witness-check.sh docs","run_in_background":true}}'
got=$(fire withjr "$wc_mention"); body=${got#*|}
[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision // "none"' 2>/dev/null)" = none ] \
  && [[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command // ""')" == job-run\ * ]] \
  && ok "a background call that only mentions witness-check.sh is wrapped, not denied" \
  || no "a background call that only mentions witness-check.sh is wrapped, not denied" "$body"
wc_chain='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"cd x && ~/.agents/skills/multi-axis-code-review/witness-check.sh --id m","run_in_background":true}}'
got=$(fire withjr "$wc_chain"); body=${got#*|}
[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
  && ok "a background witness-check.sh run after && is denied" \
  || no "a background witness-check.sh run after && is denied" "$body"

# #3001: a review axis (agent_type diff-reviewer) that stops with a background
# shell live reports to the top session, not to the worker that started it.
rv_bg=$(printf '%s' "$bg" | jq -c '. + {agent_id: "a-rev", agent_type: "diff-reviewer"}')
got=$(fire withjr "$rv_bg"); rc=${got%%|*}; body=${got#*|}
[ "$rc" = 0 ] && [ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
  && printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecisionReason' | grep -q 'foreground' \
  && [ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput // "none"')" = none ] \
  && ok "a reviewer's background call is denied, naming the foreground" \
  || no "a reviewer's background call is denied, naming the foreground" "rc=$rc $body"
got=$(fire nojr "$rv_bg"); body=${got#*|}
[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.permissionDecision' 2>/dev/null)" = deny ] \
  && ok "the reviewer deny does not depend on job-run being installed" \
  || no "the reviewer deny does not depend on job-run being installed" "$body"
rv_fg=$(printf '%s' "$fg" | jq -c '. + {agent_id: "a-rev", agent_type: "diff-reviewer"}')
got=$(fire withjr "$rv_fg"); rc=${got%%|*}; body=${got#*|}
[ "$rc" = 0 ] && [ -z "$body" ] \
  && ok "a reviewer's foreground call produces no output" \
  || no "a reviewer's foreground call produces no output" "rc=$rc $body"
worker_bg=$(printf '%s' "$bg" | jq -c '. + {agent_id: "a-worker", agent_type: "general-purpose"}')
got=$(fire withjr "$worker_bg"); body=${got#*|}
printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command // ""' | grep -q '^job-run ' \
  && ok "a worker subagent's background call is wrapped, not denied" \
  || no "a worker subagent's background call is wrapped, not denied" "$body"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
