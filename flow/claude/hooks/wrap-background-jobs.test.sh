#!/usr/bin/env bash
# Contract test for wrap-background-jobs.sh: synthetic PreToolUse JSON on stdin
# -> exit code and emitted JSON out. Nothing live is touched; `job-run` is a
# stub on a scratch PATH. This suite is the rewrite itself: the wrapped command,
# its run name, and the record it leaves when really run. What is passed through
# or denied is wrap-background-jobs-gate.test.sh.
# Run: bash flow/claude/hooks/wrap-background-jobs.test.sh
set -uo pipefail
# shellcheck source=wrap-background-jobs-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/wrap-background-jobs-testlib.sh" || exit 1

got=$(fire withjr "$bg"); rc=${got%%|*}; body=${got#*|}
cmd=$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command // ""' 2>/dev/null)
[ "$rc" = 0 ] && [[ "$cmd" == job-run\ * ]] && [[ "$cmd" == *"sleep 30; echo done"* ]] \
  && ok "a background Bash call comes back running under job-run" \
  || no "a background Bash call comes back running under job-run" "rc=$rc cmd=$cmd"

# A subagent's call names it to job-run, so its wake reaches it, not the lead
# (#1902); the main thread's carries no agent_id and its command no --agent.
sub=$(printf '%s' "$bg" | jq -c '. + {agent_id: "a-builder"}')
got=$(fire withjr "$sub"); body=${got#*|}
cmd=$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command // ""' 2>/dev/null)
[[ "$cmd" == "job-run --agent 'a-builder' --name "* ]] && [[ "$cmd" == *"sleep 30; echo done"* ]] \
  && ok "a subagent's wrapped call names the agent with --agent" \
  || no "a subagent's wrapped call names the agent with --agent" "cmd=$cmd"
got=$(fire withjr "$bg"); body=${got#*|}
cmd=$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command // ""' 2>/dev/null)
[[ "$cmd" == "job-run --name "* ]] \
  && ok "the main thread's wrapped call carries no --agent" \
  || no "the main thread's wrapped call carries no --agent" "cmd=$cmd"
# An id that is not a plain word never reaches the command line: that run
# records no launcher, and its wake goes to the lead.
bad=$(printf '%s' "$bg" | jq -c '. + {agent_id: "a b; touch /tmp/x"}')
got=$(fire withjr "$bad"); body=${got#*|}
cmd=$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command // ""' 2>/dev/null)
[[ "$cmd" == "job-run --name "* ]] && [[ "$cmd" != *touch* ]] \
  && ok "an agent_id that is not a plain word is left off the command" \
  || no "an agent_id that is not a plain word is left off the command" "cmd=$cmd"
[ "$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.run_in_background' 2>/dev/null)" = true ] \
  && ok "the rewritten call is still a background call" \
  || no "the rewritten call is still a background call" "$body"

name=$(printf '%s' "$cmd" | sed -n 's/.*--name \([^ ]*\).*/\1/p')
again=$(fire withjr "$bg"); again=${again#*|}
name2=$(printf '%s' "$again" | jq -r '.hookSpecificOutput.updatedInput.command' | sed -n 's/.*--name \([^ ]*\).*/\1/p')
[ -n "$name" ] && [ "$name" = "$name2" ] \
  && ok "the generated run name is stable for that call" \
  || no "the generated run name is stable for that call" "$name vs $name2"
different=$(fire withjr "${bg/toolu_01AbCdEfGhIjKlMnOp/toolu_01ZzYyXxWwVvUuTtSs}"); different=${different#*|}
name3=$(printf '%s' "$different" | jq -r '.hookSpecificOutput.updatedInput.command' | sed -n 's/.*--name \([^ ]*\).*/\1/p')
[ "$name" != "$name3" ] \
  && ok "a different call gets a different run name" \
  || no "a different call gets a different run name" "both $name"

# With no tool_use_id there is no stable key, so uniqueness wins: two such calls
# must not share a run directory and trip job-run's live-name refusal.
noid='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"sleep 30; echo done","run_in_background":true}}'
n1=$(fire withjr "$noid"); n1=$(printf '%s' "${n1#*|}" | jq -r '.hookSpecificOutput.updatedInput.command' | sed -n 's/.*--name \([^ ]*\).*/\1/p')
n2=$(fire withjr "$noid"); n2=$(printf '%s' "${n2#*|}" | jq -r '.hookSpecificOutput.updatedInput.command' | sed -n 's/.*--name \([^ ]*\).*/\1/p')
[ -n "$n1" ] && [ "$n1" != "$n2" ] \
  && ok "a call with no tool_use_id still gets a distinct run name" \
  || no "a call with no tool_use_id still gets a distinct run name" "$n1 vs $n2"

# On the reason field itself: $name came out of updatedInput.command, which is in
# the same body, so grepping the body would pass with no feedback at all.
printf '%s' "$body" | jq -e --arg n "$name" \
  '.hookSpecificOutput.permissionDecisionReason | test($n)' >/dev/null 2>&1 \
  && ok "the feedback names the run so its path is predictable" \
  || no "the feedback names the run so its path is predictable" "$body"

short='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"ab","tool_input":{"command":"ls -l","run_in_background":true}}'
sn=$(fire withjr "$short"); sn=$(printf '%s' "${sn#*|}" | jq -r '.hookSpecificOutput.updatedInput.command' | sed -n 's/.*--name \([^ ]*\).*/\1/p')
[ "$sn" = "ls-ab" ] \
  && ok "an id shorter than the slice still lands in the name" \
  || no "an id shorter than the slice still lands in the name" "$sn"

name_for() { # name_for <command> <description-json-fragment, e.g. ,"description":"x">
  local j
  j='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":'"$(printf '%s' "$1" | jq -Rs .)"$2',"run_in_background":true}}'
  fire withjr "$j" | sed 's/^[^|]*|//' | jq -r '.hookSpecificOutput.updatedInput.command' \
    | sed -n 's/.*--name \([^ ]*\).*/\1/p'
}
got=$(name_for 'cd /x && make test' ',"description":"Run the full test suite"')
[ "$got" = "Run-the-full-test-suite-IjKlMnOp" ] \
  && ok "the name is taken from the description when there is one" \
  || no "the name is taken from the description when there is one" "$got"
got=$(name_for 'mkdir -p /x' ',"description":""')
case "$got" in job-*) ok "an empty description with a shell-builtin or file-verb first word gets the neutral job- prefix" ;;
  *) no "an empty description with a shell-builtin or file-verb first word gets the neutral job- prefix" "$got" ;; esac
got=$(name_for 'mkdir -p /x' ',"description":"  /// "')
case "$got" in job-*) ok "a description with nothing to slug gets the neutral job- prefix for a builtin or file verb" ;;
  *) no "a description with nothing to slug gets the neutral job- prefix for a builtin or file verb" "$got" ;; esac
# The name sits unquoted in the rewritten command, so the whole command must
# still read as `job-run --name <one legal token> -- bash -c <original>`; a
# metacharacter that survived into the name would split or inject there.
meta_desc='Build $(rm -rf x) & `id`; "quoted" / path'
mj=$(jq -nc --arg d "$meta_desc" '{hook_event_name:"PreToolUse",tool_name:"Bash",tool_use_id:"toolu_01AbCdEfGhIjKlMnOp",tool_input:{command:"sleep 1",description:$d,run_in_background:true}}')
mc=$(fire withjr "$mj" | sed 's/^[^|]*|//' | jq -r '.hookSpecificOutput.updatedInput.command')
case "$mc" in
  "job-run --name "[A-Za-z0-9._-]*" -- bash -c 'sleep 1'") 
    tok=${mc#job-run --name }; tok=${tok%% -- bash -c *}
    case "$tok" in *[!A-Za-z0-9._-]*|"") no "a description with shell metacharacters yields a legal name" "$mc" ;;
      *) ok "a description with shell metacharacters yields a legal name" ;; esac ;;
  *) no "a description with shell metacharacters yields a legal name" "$mc" ;;
esac
got=$(name_for 'sleep 1' ',"description":"--- dashes   and   gaps ---"')
[ "$got" = "dashes-and-gaps-IjKlMnOp" ] \
  && ok "leading dashes are stripped and runs of separators squeezed to one dash" \
  || no "leading dashes are stripped and runs of separators squeezed to one dash" "$got"
got=$(name_for 'mkdir -p /x' ',"description":{"a":1}')
case "$got" in job-*) ok "a non-string description gets the neutral job- prefix for a builtin or file verb" ;;
  *) no "a non-string description gets the neutral job- prefix for a builtin or file verb" "$got" ;; esac
for verb in rm cd mkdir mv cp touch for while if '(cd' '{ cd'; do
  got=$(name_for "$verb -p /x" '')
  case "$got" in job-IjKlMnOp) ok "a leading $verb is never a job name" ;;
    *) no "a leading $verb is never a job name" "$got" ;; esac
done
got=$(name_for 'cd /x
make test' '')
[ "$got" = "job-IjKlMnOp" ] && ok "a multi-line command is named from its first line only" || no "a multi-line command is named from its first line only" "$got"
got=$(name_for 'make test' '')
[ "$got" = "make-IjKlMnOp" ] && ok "another first word still names the job" || no "another first word still names the job" "$got"
got=$(name_for 'sleep 1' ',"description":"A very long description that keeps going well past any sensible name length limit"')
slug=${got%-*}
[ "${#slug}" -le 40 ] && [ "${#slug}" -gt 24 ] \
  && ok "a long description is cut to 40 characters" \
  || no "a long description is cut to 40 characters" "$got"

extra='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"sleep 30","description":"a long job","timeout":600000,"run_in_background":true}}'
got=$(fire withjr "$extra"); body2=${got#*|}
[ "$(printf '%s' "$body2" | jq -r '.hookSpecificOutput.updatedInput.description')" = "a long job" ] \
  && [ "$(printf '%s' "$body2" | jq -r '.hookSpecificOutput.updatedInput.timeout')" = 600000 ] \
  && ok "description and timeout survive the rewrite" \
  || no "description and timeout survive the rewrite" "$body2"

# The unit cases above stub job-run, so nothing so far proves the rewritten
# command actually survives a shell and leaves the record it promises. This runs
# it, with a command carrying nested quotes and a non-zero exit.
real='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01EndToEndZzYyXx","tool_input":{"command":"echo '"'"'quoted \"x\"'"'"'; echo err >&2; exit 3","run_in_background":true}}'
body=$(printf '%s' "$real" | PATH="$here/../../bin:$PATH" "$hook" 2>/dev/null)
rewritten=$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command')
run_name=$(printf '%s' "$rewritten" | sed -n 's/.*--name \([^ ]*\).*/\1/p')
( export HOME="$tmp/e2e-home"; mkdir -p "$HOME"
  export PATH="$here/../../bin:$PATH"; eval "$rewritten" ) >/dev/null 2>&1
e2e_rc=$?
e2e_dir="$tmp/e2e-home/.cache/agent-jobs/$run_name"
[ "$e2e_rc" = 3 ] \
  && grep -q 'quoted "x"' "$e2e_dir/progress" 2>/dev/null \
  && grep -q 'err' "$e2e_dir/progress" 2>/dev/null \
  && grep -q '^rc=3$' "$e2e_dir/exit" 2>/dev/null \
  && ok "the rewritten command runs, keeps its quoting, and leaves a record" \
  || no "the rewritten command runs, keeps its quoting, and leaves a record" \
       "rc=$e2e_rc cmd=$rewritten $(cat "$e2e_dir/progress" "$e2e_dir/exit" 2>&1)"
line=$(HOME="$tmp/e2e-home" PATH="$here/../../bin:$PATH" job-run --status "$run_name" 2>&1)
case "$line" in finished*rc=3*) ok "--status reads back the record the hook set up" ;;
  *) no "--status reads back the record the hook set up" "$line" ;;
esac

# #1703: a call the hook wrapped gets job-run's pipefail and stage naming.
pipe_json='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01PipeFailXxYyZz","tool_input":{"command":"false | cat","run_in_background":true}}'
body=$(printf '%s' "$pipe_json" | PATH="$here/../../bin:$PATH" "$hook" 2>/dev/null)
rewritten=$(printf '%s' "$body" | jq -r '.hookSpecificOutput.updatedInput.command')
pipe_name=$(printf '%s' "$rewritten" | sed -n 's/.*--name \([^ ]*\).*/\1/p')
( export HOME="$tmp/pipe-home"; mkdir -p "$HOME"
  export PATH="$here/../../bin:$PATH"; eval "$rewritten" ) >/dev/null 2>&1
pipe_rc=$?
pipe_line=$(HOME="$tmp/pipe-home" PATH="$here/../../bin:$PATH" job-run --status "$pipe_name" 2>&1)
[ "$pipe_rc" = 1 ] && [[ "$pipe_line" == *"rc=1"*"pipeline stage 1 of 2"* ]] \
  && ok "a hook-wrapped call fails on a failed pipe stage and names the stage" \
  || no "a hook-wrapped call fails on a failed pipe stage and names the stage" "rc=$pipe_rc $pipe_line cmd=$rewritten"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
